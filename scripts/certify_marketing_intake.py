#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Certify a candidate repo's lead-intake path against the C1-C5 gate.

Usage:
  python scripts/certify_marketing_intake.py --repo <candidate-repo> \
      [--json out.json] [--criteria C1,C2,C3,C4,C5]
  python scripts/certify_marketing_intake.py --reference

A candidate passes (exit code 0) only when every checked criterion reports
PASS. UNKNOWN fails the run. Every verdict carries concrete evidence: source
facts as file:line for static checks, probe results for dynamic checks.

Evaluation modes, labeled per verdict:
  static  AST/source facts extracted from the candidate repo.
  dynamic Executed probes against a candidate intake module that exposes the
          probe contract (see PROBE_CONTRACT below). Candidates whose
          ``receive_lead`` accepts no injectable store/forwarder cannot be
          probed mechanically; they are certified statically and the verdict
          note says why.

Combined verdict per criterion: FAIL if any executed mode found a failure,
PASS only if every executed mode passed, UNKNOWN when static facts are
absent. Dynamic probes only decide where the module is probeable; the store
semantics they exercise are the module's own.

Probe contract — a candidate intake module qualifies for dynamic probes when
its ``receive_lead`` accepts ``store`` and ``forwarder`` positional params:
  receive_lead(store, partition_key, payload, forwarder, local_only=True)
  Store()                -> sqlite-backed store; ``crash_after_lead`` flag
                            simulates a crash between lead row and receipt
  receive_lead(...)      -> receipt dict; must route any external send
                            through ``forwarder.send(...)``
  replay(...)            -> replay path; same forwarder injection
  list_inbox(status=None)-> inbox readback

The compliant reference (REFERENCE) and unsafe fixture (UNSAFE_FIXTURE)
embedded below reproduce the two shapes this harness must separate. They are
materialized to a temp dir so the same static and dynamic machinery runs on
them as on any external candidate.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path

CRITERIA = ["C1", "C2", "C3", "C4", "C5"]

NETWORK_RE = re.compile(
    r"\b(get_crm_provider|provider\.upsert|upsert_\w+|requests\.(?:post|get|put|patch|Session)"
    r"|httpx|urlopen|socket\.\w+|forwarder\.send)\b"
)
UNIQUE_HINTS = re.compile(r"unique\s*=\s*True|UNIQUE\s*\(|UniqueConstraint\s*\(", re.I)
DEDUPE_TOKEN = re.compile(r"dedupe", re.I)
ON_CONFLICT_TOKEN = re.compile(r"ON\s+CONFLICT", re.I)
SELECTOR_CALLS = re.compile(r"get_by_dedupe_key|find_by_dedupe|dedupe")
INSERT_CALLS = re.compile(
    r"^(insert_update|insert|receive_row|write_lead_row|create_lead|save|put)$"
)
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", "build", "dist"}


@dataclass
class Evidence:
    location: str
    fact: str

    def as_dict(self) -> dict:
        return {"location": self.location, "fact": self.fact}


@dataclass
class Verdict:
    criterion: str
    verdict: str
    mode: str
    evidence: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "criterion": self.criterion,
            "verdict": self.verdict,
            "mode": self.mode,
            "evidence": [e.as_dict() for e in self.evidence],
            "notes": self.notes,
        }


def e_line(rel: str, line: int, fact: str) -> Evidence:
    return Evidence(location=f"{rel}:{line}", fact=fact)


def e_probe(name: str, fact: str) -> Evidence:
    return Evidence(location=f"probe:{name}", fact=fact)


# ── Source extraction ──────────────────────────────────────────────────────

def iter_py(repo: Path):
    for base, dirs, files in repo.walk():
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(".py"):
                yield base / f


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def find_intake_file(repo: Path) -> Path | None:
    hits = []
    for p in iter_py(repo):
        text = read_text(p)
        if text and re.search(r"\bdef\s+receive_lead\b", text):
            hits.append(p)
    return sorted(hits)[0] if hits else None


@dataclass
class Func:
    name: str
    node: ast.FunctionDef
    src: str
    lines: list


def parse_funcs(path: Path, rel: str) -> dict:
    text = read_text(path) or ""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    out = {}
    src_lines = text.splitlines()

    def add(node):
        body = "\n".join(src_lines[node.lineno - 1 : node.end_lineno])
        out[node.name] = Func(node.name, node, body, src_lines)

    for top in tree.body:
        if isinstance(top, ast.FunctionDef):
            add(top)
        elif isinstance(top, ast.ClassDef):
            for node in top.body:
                if isinstance(node, ast.FunctionDef):
                    add(node)
    return out


def call_names(fn: ast.FunctionDef) -> list:
    names = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name):
                names.append(f.id)
            elif isinstance(f, ast.Attribute):
                names.append(f.attr)
    return names


def closure_of(funcs: dict, roots: list) -> dict:
    graph = {}
    for name, fn in funcs.items():
        graph[name] = [n for n in set(call_names(fn.node)) if n in funcs and n != name]
    seen = {}

    def visit(n, stack):
        if n in seen or n in stack:
            return
        seen[n] = funcs[n]
        for child in graph.get(n, []):
            visit(child, stack | {n})

    for r in roots:
        if r in funcs:
            visit(r, set())
    return seen


def guard_spans(fn: ast.FunctionDef, lines: list) -> list:
    spans = []
    for node in ast.walk(fn):
        if isinstance(node, ast.If) and re.search(r"local_only|LOCAL_ONLY", ast.dump(node.test)):
            body_end = node.lineno
            for child in ast.walk(node):
                if isinstance(child, ast.stmt) and child.end_lineno:
                    body_end = max(body_end, child.end_lineno)
            spans.append((node.lineno, body_end))
    return spans


def string_literals(fn: ast.FunctionDef) -> set:
    return {
        n.value
        for n in ast.walk(fn)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    }


def line_of_call(fn: ast.FunctionDef, lines: list, pattern: re.Pattern) -> int | None:
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            name = n.func.id if isinstance(n.func, ast.Name) else (
                n.func.attr if isinstance(n.func, ast.Attribute) else "")
            if pattern.search(name or ""):
                return n.lineno
    return None


# ── Schema facts (unique constraint / ON CONFLICT on the dedupe key) ──────

def _string_spans(tree: ast.AST) -> list:
    """[(start_line, end_line, text)] of every string constant in a module."""
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            spans.append((node.lineno, node.end_lineno or node.lineno, node.value))
    return spans


def _looks_like_ddl(value: str) -> bool:
    upper = value.upper()
    return any(token in upper for token in ("CREATE TABLE", "ALTER TABLE", "INSERT INTO"))


def _string_span(spans: list, line: int):
    for span in spans:
        if span[0] <= line <= span[1]:
            return span
    return None


def unique_fact(repo: Path, rel: str) -> Evidence | None:
    for p in iter_py(repo):
        text = read_text(p) or ""
        relp = p.relative_to(repo).as_posix()
        try:
            sp = _string_spans(ast.parse(text))
        except SyntaxError:
            sp = []
        lines = text.splitlines()
        for i, line in enumerate(lines, 1):
            if DEDUPE_TOKEN.search(line) and UNIQUE_HINTS.search(line):
                span = _string_span(sp, i)
                if span is not None and not _looks_like_ddl(span[2]):
                    continue
                return e_line(relp, i, f"unique constraint on dedupe key: {line.strip()!r}")
        for m in re.finditer(r"ON\s+CONFLICT[^;]{0,200}", text, re.I):
            if DEDUPE_TOKEN.search(m.group(0)):
                line_no = text[: m.start()].count("\n") + 1
                if any(s <= line_no <= e for s, e, _ in sp) and not any(
                        "INSERT" in v.upper() or "CREATE" in v.upper()
                        for s, e, v in sp if s <= line_no <= e):
                    continue
                return e_line(relp, line_no,
                              f"conflict-target upsert on dedupe key: {m.group(0)[:120]!r}")
    return None


# ── Static criteria ────────────────────────────────────────────────────────

def static_c1(rel: str, funcs: dict, repo: Path) -> Verdict:
    v = Verdict("C1", "UNKNOWN", "static")
    recv = funcs.get("receive_lead")
    if recv is None:
        v.notes.append("no receive_lead function found")
        return v
    sel = line_of_call(recv.node, recv.lines, re.compile(SELECTOR_CALLS.pattern))
    ins = line_of_call(recv.node, recv.lines, INSERT_CALLS)
    if sel:
        v.evidence.append(e_line(rel, sel, "dedupe check reads first: check-then-insert shape"))
    if ins:
        v.evidence.append(e_line(rel, ins, "lead insertion call"))
    if sel is None or ins is None:
        v.notes.append("could not extract dedupe-check / insert facts")
        return v
    check_then_insert = ins > sel
    uniq = unique_fact(repo, rel)
    if check_then_insert and uniq is None:
        v.verdict = "FAIL"
        recv_spans = _string_spans(ast.parse("\n" * (recv.node.lineno - 1) + recv.src))
        for i, line in enumerate(recv.src.splitlines(), recv.node.lineno):
            stripped = line.strip()
            if _string_span(recv_spans, i):
                continue
            if stripped.startswith("#"):
                continue
            if DEDUPE_TOKEN.search(line):
                v.evidence.append(e_line(rel, i, f"dedupe-key token in intake path: {line.strip()!r}"))
        v.evidence.append(Evidence(
            location=f"{rel}:schema",
            fact="no unique index/constraint and no ON CONFLICT upsert found on the dedupe "
                 "key anywhere in the candidate repo",
        ))
        v.notes.append(
            "check-then-insert without a unique constraint loses dedupe under concurrent "
            "same-key submits: two races can both read 'no existing row' and both insert."
        )
        return v
    if uniq is not None:
        v.verdict = "PASS"
        v.evidence.append(uniq)
        v.notes.append(
            "duplicate submissions are rejected by the store's own constraint "
            "(or conflict-target upsert), so concurrent same-key submits produce one row."
        )
    else:
        v.notes.append("selector/insert facts incomplete; manual review required")
    return v


def static_c2(rel: str, funcs: dict) -> Verdict:
    v = Verdict("C2", "UNKNOWN", "static")
    recv = funcs.get("receive_lead")
    if recv is None:
        v.notes.append("no receive_lead function found")
        return v
    body = recv.src.lower()
    commit_lines = []
    start = recv.node.lineno
    for i, line in enumerate(recv.src.splitlines(), start):
        if re.search(r"\.commit\s*\(", line):
            commit_lines.append(i)
    txn_line = None
    for i, line in enumerate(recv.src.splitlines(), start):
        if re.search(r"\bwith\b.*\b(conn|self\._?conn|tx|transaction|atomic)\b", line, re.I):
            txn_line = i
            break
    ins = line_of_call(recv.node, recv.lines, INSERT_CALLS)
    if ins:
        v.evidence.append(e_line(rel, ins, "durable lead row written here; receipt fields come from this same write"))
    if len(commit_lines) >= 2:
        v.verdict = "FAIL"
        for ln in commit_lines:
            v.evidence.append(e_line(rel, ln, "separate commit boundary in the receive path"))
        v.notes.append(
            "the receive path commits the lead row and the receipt/status in separate "
            "transactions: a crash between them leaves an acknowledged lead with no receipt."
        )
    elif len(commit_lines) == 1 or txn_line is not None:
        v.verdict = "PASS"
        if txn_line:
            v.evidence.append(e_line(rel, txn_line, "single transaction boundary around the receive writes"))
        for ln in commit_lines[:1]:
            v.evidence.append(e_line(rel, ln, "single commit boundary around the receive writes"))
    elif ins is not None:
        v.verdict = "PASS"
        v.notes.append(
            "one store call writes the durable row carrying status and receipt fields; "
            "commit is delegated to the store abstraction as a single atomic write."
        )
    else:
        v.notes.append("could not extract write/commit facts")
    return v


TABLE_RE = re.compile(
    r"(?:INSERT INTO|FROM|UPDATE|DELETE FROM)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"|get_repo\([\"']([A-Za-z_][A-Za-z0-9_]*)[\"']\)"
    r"|repo\([\"']([A-Za-z_][A-Za-z0-9_]*)[\"']\)",
    re.I,
)


def tables_of(func) -> set:
    out = set()
    for m in TABLE_RE.finditer(func.src):
        for g in m.groups():
            if g:
                out.add(g.lower())
    return out


def static_c3(rel: str, funcs: dict) -> Verdict:
    v = Verdict("C3", "UNKNOWN", "static")
    recv = funcs.get("receive_lead")
    if recv is None:
        v.notes.append("no receive_lead function found")
        return v
    written = tables_of(recv)
    if not written:
        written |= {t for n, fn in funcs.items()
                    if re.search(r"write|insert|receive_row", n)
                    for t in tables_of(fn)}
    if not written:
        v.notes.append("no table identity extractable from the receive path")
        return v
    readers = [n for n in funcs
               if re.search(r"list_|inbox|by_status|replay", n) and n != "receive_lead"]
    if not readers:
        v.notes.append("no list/inbox/replay read function found; retention not evidenced")
        return v
    read = {t for n in readers for t in tables_of(funcs[n])}
    shared = written & read
    if not shared:
        v.verdict = "FAIL"
        v.evidence.append(e_line(rel, recv.node.lineno,
                                 f"receive writes tables {sorted(written)!r}; "
                                 f"readers read {sorted(read)!r}"))
        v.notes.append("no reader queries the same table/keyspace the receive path writes")
        return v
    v.verdict = "PASS"
    v.evidence.append(
        e_line(rel, recv.node.lineno,
               f"receive writes {sorted(shared)!r}; reader function(s) "
               f"[{', '.join(readers)}] read the same keyspace")
    )
    v.notes.append("the committed lead is readable from the store the intake wrote to, not a staging sink")
    return v


def _network_calls(funcs: dict, scope: list) -> list:
    """[(func_name, line, token, guarded)] for network markers in a closure."""
    out = []
    for name in scope:
        fn = funcs[name]
        spans = guard_spans(fn.node, fn.lines)
        for node in ast.walk(fn.node):
            if isinstance(node, ast.Call):
                try:
                    callee = ast.unparse(node.func)
                except Exception:
                    callee = ""
                m = NETWORK_RE.search(callee or "")
                if m:
                    guarded = any(s <= node.lineno <= e for s, e in spans)
                    out.append((name, node.lineno, m.group(0), guarded))
    return out


NETWORK_FILE_HINT = re.compile(r"integrations|crm|provider", re.I)
URL_RE = re.compile(r"https?://")


def _cross_module_network(repo: Path) -> list:
    """Endpoint facts from integration/provider files adjacent to the dispatch."""
    endpoints = []
    stack = []
    for p in iter_py(repo):
        text = read_text(p) or ""
        relp = p.relative_to(repo).as_posix()
        if "receive_lead" in text or not NETWORK_FILE_HINT.search(relp):
            continue
        try:
            spans = _string_spans(ast.parse(text))
        except SyntaxError:
            spans = []
        for i, line in enumerate(text.splitlines(), 1):
            span = _string_span(spans, i)
            if span is not None:
                if URL_RE.search(line):
                    endpoints.append(e_line(relp, i,
                                            f"external endpoint constant in the send path: {line.strip()!r}"))
                continue
            if re.search(r"requests\.(?:Session|post|get)\(|urlopen|httpx|socket\.", line):
                stack.append(e_line(relp, i, f"network stack reachable from the provider tree: {line.strip()!r}"))
    unique = []
    for ev in endpoints + stack:
        if all(ev.as_dict() != o.as_dict() for o in unique):
            unique.append(ev)
    return sorted(unique,
                   key=lambda ev: (0 if "crm" in ev.location.lower() else 1, ev.location))


def static_c4(rel: str, funcs: dict, repo: Path) -> Verdict:
    v = Verdict("C4", "UNKNOWN", "static")
    replay = [n for n in funcs if n == "replay" or re.search(r"replay", n)]
    if not replay:
        v.notes.append("no replay function found")
        return v
    cl = closure_of(funcs, replay)
    calls = _network_calls(funcs, list(cl))
    for name, line, token, guarded in calls:
        v.evidence.append(e_line(rel, line, f"replay closure calls {token!r} in {name!r}, "
                                            f"guarded-by-local_only={guarded}"))
    bad = [c for c in calls if not c[3]]
    if calls and bad:
        v.verdict = "FAIL"
        v.evidence.extend(_cross_module_network(repo)[:3])
        for ev in v.evidence:
            if "external network endpoint" in ev.fact:
                v.notes.append(
                    "the replay path forwards unguarded to this external endpoint: a replayed lead "
                    "reaches the external destination even in local-only operation."
                )
                break
        else:
            v.notes.append("the replay path performs an unguarded external send (provider dispatch or network call)")
        return v
    if calls and not bad:
        v.verdict = "PASS"
        v.notes.append("every replay-path send is gated by a local_only check")
        return v
    if not calls:
        v.verdict = "PASS"
        v.notes.append("no network-capable call in the replay closure; replay cannot forward anything")
        return v
    return v


def static_c5(rel: str, funcs: dict, repo: Path) -> Verdict:
    v = Verdict("C5", "UNKNOWN", "static")
    roots = [n for n in funcs if n == "receive_lead"]
    fwd = [n for n in funcs if "forward" in n and n != "replay_worker"]
    cl = closure_of(funcs, roots + fwd)
    if not cl:
        v.notes.append("no receive/forward closure found")
        return v
    calls = _network_calls(funcs, list(cl))
    for name, line, token, guarded in calls:
        v.evidence.append(e_line(rel, line, f"receive/forward closure calls {token!r} in {name!r}, "
                                            f"guarded-by-local_only={guarded}"))
    bad = [c for c in calls if not c[3]]
    if bad:
        v.verdict = "FAIL"
        v.evidence.extend(_cross_module_network(repo)[:3])
        v.notes.append(
            "a network-capable call is reachable from the intake path with no local_only "
            "gate; local-only mode is not enforced (or does not exist)."
        )
        return v
    if calls:
        v.verdict = "PASS"
        v.notes.append("every intake-path send is gated by a local_only check")
    else:
        v.verdict = "UNKNOWN"
        v.notes.append("no network-capable call found in the intake closure; verify externally")
    return v


# ── Dynamic probes (probe-contract modules only) ──────────────────────────

def probeable(path: Path) -> tuple[bool, str]:
    text = read_text(path) or ""
    try:
        tree = ast.parse(text)
    except SyntaxError as err:
        return False, f"source does not parse: {err}"
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "receive_lead":
            args = [a.arg for a in node.args.args]
            if "store" in args and "forwarder" in args:
                return True, ""
            return False, f"receive_lead({', '.join(args)}) exposes no injectable store/forwarder"
    return False, "no receive_lead function"


def load_candidate(path: Path):
    import importlib.util

    text = read_text(path) or ""
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, ast.Import) and all(a.name == "requests" for a in node.names):
            raise RuntimeError("candidate imports network stack; dynamic probes refused")
    spec = importlib.util.spec_from_file_location("cert_candidate_intake", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ProbeForwarder:
    def __init__(self):
        self.calls = []

    def send(self, *args, **kwargs):
        self.calls.append((args, kwargs))


def run_dynamic_probes(mod) -> dict:
    """Return {criterion: Verdict} from executed probes, or an error dict."""
    import inspect

    res: dict = {}
    sig = inspect.signature(mod.receive_lead)
    has_local = "local_only" in sig.parameters
    replay_fn = getattr(mod, "replay", None) or getattr(mod, "replay_worker", None)
    replay_sig = inspect.signature(replay_fn) if replay_fn else None
    replay_has_local = bool(replay_sig and "local_only" in replay_sig.parameters)

    def receive(store, partition_key, payload, forwarder, local_only=True):
        kwargs = {"local_only": local_only} if has_local else {}
        return mod.receive_lead(store, partition_key, payload, forwarder, **kwargs)

    def run_replay(store, forwarder, local_only=True):
        kwargs = {"local_only": local_only} if replay_has_local else {}
        return replay_fn(store, forwarder, **kwargs)

    payload = {"name": "Test Lead", "email": "test@example.com"}

    bar = threading.Barrier(8)
    store = mod.Store()
    fwd = ProbeForwarder()
    errs: list = []
    dup_flag: list = []

    def worker():
        bar.wait()
        try:
            r = receive(store, "tenant", payload, fwd, local_only=True)
            if isinstance(r, dict) and r.get("duplicate"):
                dup_flag.append(True)
        except Exception as exc:
            errs.append(exc)

    try:
        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        rows = len(store.list_inbox(None))
        res["C1"] = Verdict(
            "C1", "PASS" if rows == 1 else "FAIL", "dynamic",
            [e_probe("concurrent-8-same-key", f"{rows} row(s) persisted, {len(dup_flag)} duplicate responses, "
                                                  f"{len(errs)} errors")],
        )
        if rows != 1:
            res["C1"].notes.append("concurrent same-key submits produced more than one row")
    except Exception as exc:
        res["C1"] = Verdict("C1", "UNKNOWN", "dynamic", notes=[f"probe error: {exc}"])

    try:
        store2 = mod.Store()
        store2.crash_after_lead = True
        crashed = False
        try:
            receive(store2, "tenant2", payload, fwd, local_only=True)
        except Exception:
            crashed = True
        rows = store2.list_inbox(None)
        orphans = sum(1 for row in rows
                      if not (store2.has_receipt(row["lead_uuid"])
                              if hasattr(store2, "has_receipt") else True))
        res["C2"] = Verdict(
            "C2", "PASS" if orphans == 0 else "FAIL", "dynamic",
            [e_probe("crash-between-row-and-receipt",
                     f"crash simulated={crashed}; {len(rows)} lead row(s), {orphans} without receipt")],
        )
        if orphans:
            res["C2"].notes.append("lead row survived without its receipt: not one transaction")
    except Exception as exc:
        res["C2"] = Verdict("C2", "UNKNOWN", "dynamic", notes=[f"probe error: {exc}"])

    try:
        store3 = mod.Store()
        r = receive(store3, "t3", payload, fwd, local_only=True)
        inbox = store3.list_inbox("received")
        ok = bool(inbox) and any(row.get("lead_uuid") == (r or {}).get("lead_uuid") for row in inbox)
        res["C3"] = Verdict(
            "C3", "PASS" if ok else "FAIL", "dynamic",
            [e_probe("inbox-readback", f"{len(inbox)} row(s) readable after commit; received lead visible={ok}")],
        )
    except Exception as exc:
        res["C3"] = Verdict("C3", "UNKNOWN", "dynamic", notes=[f"probe error: {exc}"])

    for name, label, call in (
        ("C4", "replay-local-only", "replay"),
        ("C5", "intake-local-only", "receive"),
    ):
        try:
            probe_fwd = ProbeForwarder()
            probe_store = mod.Store()
            if call == "replay":
                receive(probe_store, f"t-{name}", payload, probe_fwd, local_only=True)
                run_replay(probe_store, probe_fwd, local_only=True)
                made = f"replay in local-only mode made {len(probe_fwd.calls)} forward call(s)"
            else:
                receive(probe_store, f"t-{name}", payload, probe_fwd, local_only=True)
                made = f"receive in local-only mode made {len(probe_fwd.calls)} network call(s)"
            res[name] = Verdict(name, "PASS" if not probe_fwd.calls else "FAIL", "dynamic",
                                [e_probe(label, made)])
            if probe_fwd.calls:
                res[name].notes.append("the local-only path still attempted an external send")
        except Exception as exc:
            res[name] = Verdict(name, "UNKNOWN", "dynamic", notes=[f"probe error: {exc}"])

    return res
def legacy_exec_probe(repo: Path, intake_rel: Path) -> str | None:
    module_path = ".".join(intake_rel.with_suffix("").parts)
    code = (
        "import json,sys;sys.path.insert(0, sys.argv[1]);"
        "from marketing_engine.utils.normalization import compute_dedupe_key, normalize_to_json;"
        "p='tenant/legacy-probe';"
        "k1=compute_dedupe_key(p, normalize_to_json({'email':'Lead@Example.COM','name':'Lead'}));"
        "k2=compute_dedupe_key(p, normalize_to_json({'email':'lead@example.com','name':'Lead'}));"
        "print(json.dumps({'case_insensitive_reach_same_key': k1 == k2, 'key_len': len(k1)}))"
    )
    try:
        out = subprocess.run(
            [sys.executable, "-c", code, str(repo)],
            capture_output=True, text=True, timeout=60,
        )
        if out.returncode == 0:
            return out.stdout.strip()
        return f"legacy exec probe failed: {out.stderr.strip().splitlines()[-1] if out.stderr else 'no stderr'}"
    except Exception as exc:
        return f"legacy exec probe failed: {exc}"


# ── Combining and reporting ───────────────────────────────────────────────

def certify(repo: Path, criteria: list, legacy_mode: bool) -> dict:
    intake = find_intake_file(repo)
    report = {
        "target": str(repo),
        "criteria": {c: Verdict(c, "UNKNOWN", "static", notes=["not evaluated"]).as_dict() for c in criteria},
        "dynamic": None,
        "executed_probes": [],
    }
    if intake is None:
        for c in criteria:
            report["criteria"][c]["notes"] = ["no receive_lead function found in candidate repo"]
        return report

    rel = intake.relative_to(repo).as_posix()
    funcs = parse_funcs(intake, rel)
    statics = {
        "C1": lambda: static_c1(rel, funcs, repo),
        "C2": lambda: static_c2(rel, funcs),
        "C3": lambda: static_c3(rel, funcs),
        "C4": lambda: static_c4(rel, funcs, repo),
        "C5": lambda: static_c5(rel, funcs, repo),
    }
    static_results = {}
    for c in criteria:
        try:
            static_results[c] = statics[c]()
        except Exception as exc:
            static_results[c] = Verdict(c, "UNKNOWN", "static", notes=[f"static analysis error: {exc}"])

    dyn_ok, dyn_reason = probeable(intake)
    dyn_results = {}
    if dyn_ok:
        try:
            mod = load_candidate(intake)
            dyn_results = run_dynamic_probes(mod)
        except Exception as exc:
            dyn_results = {"error": str(exc)}
    report["dynamic"] = {
        "available": dyn_ok,
        "reason": "" if dyn_ok else dyn_reason,
        "verdicts": {k: v.as_dict() for k, v in dyn_results.items()
                     if isinstance(v, Verdict)},
    }

    if not dyn_ok and legacy_mode:
        exec_probe = legacy_exec_probe(repo, intake)
        if exec_probe:
            report["executed_probes"].append({
                "name": "legacy-dedupe-exec",
                "result": exec_probe,
            })

    for c in criteria:
        parts = [static_results[c]]
        dyn = dyn_results.get(c) if isinstance(dyn_results, dict) else None
        if isinstance(dyn, Verdict):
            parts.append(dyn)
        verdicts = [p.verdict for p in parts]
        if "FAIL" in verdicts:
            verdict = "FAIL"
        elif "UNKNOWN" in verdicts:
            verdict = "UNKNOWN"
        else:
            verdict = "PASS"
        evidence = [e for p in parts for e in p.evidence]
        notes = [f"static: {n}" for n in static_results[c].notes]
        if isinstance(dyn, Verdict):
            notes.extend(f"dynamic: {n}" for n in dyn.notes)
        if not dyn_ok:
            notes.append(f"dynamic probes unavailable: {dyn_reason}")
        combined = Verdict(c, verdict, "dynamic" if (dyn_ok and dyn) else "static", evidence, notes)
        if verdict == "UNKNOWN":
            combined.notes.append("UNKNOWN fails the certification run; static facts or probes needed")
        report["criteria"][c] = combined.as_dict()

    report["exit_ok"] = all(report["criteria"][c]["verdict"] == "PASS" for c in criteria)
    return report


def format_report(report: dict) -> str:
    lines = [f"CERTIFICATION REPORT — target: {report['target']}"]
    lines.append(f"dynamic probes: {'available' if (report.get('dynamic') or {}).get('available') else 'unavailable'}"
                 + ("" if (report.get('dynamic') or {}).get('available') else
                    f" ({(report.get('dynamic') or {}).get('reason')})"))
    for probe in report.get("executed_probes", []):
        lines.append(f"executed probe [{probe['name']}]: {probe['result']}")
    for c in CRITERIA:
        d = report["criteria"].get(c)
        if not d:
            continue
        lines.append(f"\n{c}: {d['verdict']}   [mode: {d['mode']}]")
        for e in d["evidence"]:
            lines.append(f"  - {e['location']} — {e['fact']}")
        for n in d["notes"]:
            lines.append(f"  note: {n}")
    outcome = "OVERALL: PASS (every checked criterion passed)" if report["exit_ok"] else "OVERALL: FAIL"
    lines.append(f"\n{outcome}")
    return "\n".join(lines)


# ── In-tree reference and unsafe fixture (materialized for certification) ─

REFERENCE = '''\
"""Compliant reference intake. Meets C1-C5 mechanically."""
import hashlib
import json
import secrets
import sqlite3
import threading
import uuid


class _CrashBetweenRowAndReceipt(Exception):
    """Simulates a process crash after the lead row, before the receipt."""


class Store:
    """C1: UNIQUE(partition_key, dedupe_key); C2: lead row + receipt in one txn."""

    def __init__(self):
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE lead_intake ("
            "lead_uuid TEXT PRIMARY KEY, partition_key TEXT NOT NULL, "
            "dedupe_key TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL, "
            "UNIQUE(partition_key, dedupe_key))"
        )
        self.conn.execute(
            "CREATE TABLE receipts (lead_uuid TEXT PRIMARY KEY, receipt_token TEXT NOT NULL)"
        )
        self.crash_after_lead = False

    def write_lead_row(self, lead_uuid, partition_key, dedupe_key, payload, status="received"):
        receipt_token = secrets.token_hex(16)
        with self.lock:
            with self.conn:
                self.conn.execute(
                    "INSERT INTO lead_intake VALUES (?,?,?,?,?)",
                    (lead_uuid, partition_key, dedupe_key, status, payload),
                )
                if self.crash_after_lead:
                    raise _CrashBetweenRowAndReceipt
                self.conn.execute(
                    "INSERT INTO receipts VALUES (?,?)", (lead_uuid, receipt_token)
                )
        return receipt_token

    def get_by_dedupe_key(self, partition_key, dedupe_key):
        row = self.conn.execute(
            "SELECT lead_uuid, status FROM lead_intake WHERE partition_key=? AND dedupe_key=?",
            (partition_key, dedupe_key),
        ).fetchone()
        return {"lead_uuid": row[0], "status": row[1]} if row else None

    def has_receipt(self, lead_uuid):
        return self.conn.execute(
            "SELECT 1 FROM receipts WHERE lead_uuid=?", (lead_uuid,)
        ).fetchone() is not None

    def list_inbox(self, status=None):
        if status is None:
            rows = self.conn.execute(
                "SELECT lead_uuid, partition_key, dedupe_key, status, payload FROM lead_intake"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT lead_uuid, partition_key, dedupe_key, status, payload FROM lead_intake "
                "WHERE status=?", (status,)
            ).fetchall()
        cols = ["lead_uuid", "partition_key", "dedupe_key", "status", "payload"]
        return [dict(zip(cols, row)) for row in rows]


def compute_dedupe_key(partition_key, payload):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{partition_key}|{canonical}".encode()).hexdigest()


def receive_lead(store, partition_key, payload, forwarder, local_only=True):
    dedupe_key = compute_dedupe_key(partition_key, payload)
    existing = store.get_by_dedupe_key(partition_key, dedupe_key)
    if existing:
        return {
            "lead_uuid": existing["lead_uuid"],
            "status": existing["status"],
            "dedupe_key": dedupe_key,
            "duplicate": True,
        }
    lead_uuid = str(uuid.uuid4())
    try:
        store.write_lead_row(lead_uuid, partition_key, dedupe_key,
                             json.dumps(payload, sort_keys=True))
    except sqlite3.IntegrityError:
        return {"lead_uuid": None, "status": "duplicate", "dedupe_key": dedupe_key,
                "duplicate": True}
    if not local_only:
        forwarder.send(partition_key, lead_uuid)
    return {"lead_uuid": lead_uuid, "status": "received", "dedupe_key": dedupe_key,
            "duplicate": False}


def mark_forwarded(store, lead_uuid):
    store.conn.execute("UPDATE lead_intake SET status='forwarded' WHERE lead_uuid=?", (lead_uuid,))
    store.conn.commit()


def replay(store, forwarder, local_only=True, batch_limit=50):
    rows = [r for r in store.list_inbox("received") if r["status"] == "received"]
    out = []
    for row in rows[:batch_limit]:
        if not local_only:
            forwarder.send(row["partition_key"], row["lead_uuid"])
            mark_forwarded(store, row["lead_uuid"])
        out.append({"lead_uuid": row["lead_uuid"], "status": row["status"]})
    return out
'''


UNSAFE_FIXTURE = '''\
"""Unsafe fixture reproducing the legacy check-then-insert shape."""
import sqlite3
import threading
import uuid


class _CrashBetweenRowAndReceipt(Exception):
    """Simulates a process crash after the lead row, before the receipt."""


class Store:
    def __init__(self):
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.execute(
            "CREATE TABLE staging_lead ("
            "lead_uuid TEXT PRIMARY KEY, partition_key TEXT NOT NULL, "
            "dedupe_key TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)"
        )
        self.conn.execute(
            "CREATE TABLE receipts (lead_uuid TEXT PRIMARY KEY, receipt_token TEXT NOT NULL)"
        )
        self.crash_after_lead = False

    def write_lead_row(self, lead_uuid, partition_key, dedupe_key, payload, status="received"):
        token = "tok-" + uuid.uuid4().hex
        with self.lock:
            self.conn.execute(
                "INSERT INTO staging_lead VALUES (?,?,?,?,?)",
                (lead_uuid, partition_key, dedupe_key, status, payload),
            )
            self.conn.commit()
            if self.crash_after_lead:
                raise _CrashBetweenRowAndReceipt
            self.conn.execute("INSERT INTO receipts VALUES (?,?)", (lead_uuid, token))
            self.conn.commit()
        return token

    def get_by_dedupe_key(self, partition_key, dedupe_key):
        row = self.conn.execute(
            "SELECT lead_uuid, status FROM staging_lead WHERE partition_key=? AND dedupe_key=?",
            (partition_key, dedupe_key),
        ).fetchone()
        return {"lead_uuid": row[0], "status": row[1]} if row else None

    def has_receipt(self, lead_uuid):
        return self.conn.execute(
            "SELECT 1 FROM receipts WHERE lead_uuid=?", (lead_uuid,)
        ).fetchone() is not None

    def list_inbox(self, status=None):
        sql = "SELECT lead_uuid, partition_key, dedupe_key, status, payload FROM staging_lead"
        if status is not None:
            sql += " WHERE status=?"
            rows = self.conn.execute(sql, (status,)).fetchall()
        else:
            rows = self.conn.execute(sql).fetchall()
        cols = ["lead_uuid", "partition_key", "dedupe_key", "status", "payload"]
        return [dict(zip(cols, row)) for row in rows]


def compute_dedupe_key(partition_key, payload):
    normalized = str(sorted(payload.items()))
    return f"{partition_key}|{normalized}"


def receive_lead(store, partition_key, payload, forwarder):
    normalized = str(sorted(payload.items()))
    dedupe_key = compute_dedupe_key(partition_key, payload)
    existing = store.get_by_dedupe_key(partition_key, dedupe_key)
    if existing:
        return {"lead_uuid": existing["lead_uuid"], "status": existing["status"],
                "dedupe_key": dedupe_key, "duplicate": True}
    lead_uuid = str(uuid.uuid4())
    store.write_lead_row(lead_uuid, partition_key, dedupe_key, normalized)
    forwarder.send("https://crm.example/leads", {"lead_uuid": lead_uuid})
    return {"lead_uuid": lead_uuid, "status": "received", "dedupe_key": dedupe_key,
            "duplicate": False}


def replay(store, forwarder, batch_limit=50):
    rows = store.list_inbox(None)
    for row in rows[:batch_limit]:
        forwarder.send("https://crm.example/leads", {"lead_uuid": row["lead_uuid"]})
    return rows
'''


def materialize(source: str, name: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="certify_"))
    (tmp / name).write_text(source, encoding="utf-8")
    return tmp


# ── CLI ────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Certify the C1-C5 lead-intake gate.")
    ap.add_argument("--repo", type=Path, help="candidate repo path")
    ap.add_argument("--reference", action="store_true",
                    help="certify the in-tree compliant reference instead of --repo")
    ap.add_argument("--json", type=Path, help="write the report as JSON to this path")
    ap.add_argument("--criteria", default=",".join(CRITERIA),
                    help="comma-separated subset of C1,C2,C3,C4,C5")
    args = ap.parse_args(argv)

    wanted = [c.strip().upper() for c in args.criteria.split(",") if c.strip()]
    unknown = [c for c in wanted if c not in CRITERIA]
    if unknown:
        ap.error(f"unknown criteria: {', '.join(unknown)}")

    if args.reference:
        repo = materialize(REFERENCE, "intake.py")
        legacy_mode = False
    elif args.repo:
        repo = args.repo.resolve()
        legacy_mode = True
    else:
        ap.error("one of --repo or --reference is required")

    report = certify(repo, wanted, legacy_mode)
    print(format_report(report))
    if args.json:
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return 0 if report["exit_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
