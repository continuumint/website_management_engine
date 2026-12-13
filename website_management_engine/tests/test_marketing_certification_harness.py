# -*- coding: utf-8 -*-
"""Unit-mode tests for the marketing-intake certification harness.

The harness is exercised through its CLI against two in-tree candidates it
ships itself: the compliant reference (must PASS every criterion) and the
unsafe fixture (reproduces the legacy check-then-insert dedupe; must FAIL).
No external repo path is consulted.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[2] / "scripts" / "certify_marketing_intake.py"
SPEC = importlib.util.spec_from_file_location("certify_marketing_intake", HARNESS)
HARNESS_MOD = importlib.util.module_from_spec(SPEC)
sys.modules["certify_marketing_intake"] = HARNESS_MOD
SPEC.loader.exec_module(HARNESS_MOD)


def _materialize(source: str, name: str, tmp_path: Path) -> Path:
    repo = tmp_path / name
    repo.mkdir(parents=True)
    (repo / "intake.py").write_text(source, encoding="utf-8")
    return repo


def _run_harness(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HARNESS), *args],
        capture_output=True, text=True, timeout=timeout,
    )


def test_compliant_reference_passes_all_criteria(tmp_path):
    repo = _materialize(HARNESS_MOD.REFERENCE, "reference", tmp_path)
    out = tmp_path / "reference.json"
    proc = _run_harness("--repo", str(repo), "--json", str(out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert set(report["criteria"]) == {"C1", "C2", "C3", "C4", "C5"}
    for criterion, verdict in report["criteria"].items():
        assert verdict["verdict"] == "PASS", (criterion, verdict)
        assert verdict["evidence"], f"{criterion} verdict without evidence"


def test_unsafe_fixture_fails_check_then_insert_dedupe(tmp_path):
    repo = _materialize(HARNESS_MOD.UNSAFE_FIXTURE, "unsafe", tmp_path)
    out = tmp_path / "unsafe.json"
    proc = _run_harness("--repo", str(repo), "--json", str(out))
    assert proc.returncode == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    c1 = report["criteria"]["C1"]
    assert c1["verdict"] == "FAIL"
    facts = " ".join(e["fact"] for e in c1["evidence"])
    assert "check-then-insert" in facts
    assert "no unique index/constraint" in facts
    c4 = report["criteria"]["C4"]
    assert c4["verdict"] == "FAIL"


def test_unsafe_fixture_c1_race_probe_persists_multiple_rows(tmp_path):
    """The executed probe shows the duplicate rows, not just the static shape."""
    repo = _materialize(HARNESS_MOD.UNSAFE_FIXTURE, "unsafe", tmp_path)
    out = tmp_path / "unsafe.json"
    _run_harness("--repo", str(repo), "--json", str(out))
    report = json.loads(out.read_text(encoding="utf-8"))
    probes = [e for e in report["criteria"]["C1"]["evidence"]
              if e["location"] == "probe:concurrent-8-same-key"]
    assert probes and "persisted" in probes[0]["fact"] and "1 row(s)" not in probes[0]["fact"]


def test_every_verdict_carries_evidence(tmp_path):
    for name, source in (("reference", HARNESS_MOD.REFERENCE), ("unsafe", HARNESS_MOD.UNSAFE_FIXTURE)):
        repo = _materialize(source, name, tmp_path / name)
        report = HARNESS_MOD.certify(repo, ["C1", "C2", "C3", "C4", "C5"], False)
        for criterion, verdict in report["criteria"].items():
            assert verdict["evidence"], (name, criterion, verdict)
            for item in verdict["evidence"]:
                assert item["location"] and item["fact"], (name, criterion, item)


def test_criteria_subset_limits_report(tmp_path):
    repo = _materialize(HARNESS_MOD.REFERENCE, "subset", tmp_path)
    out = tmp_path / "subset.json"
    proc = _run_harness("--repo", str(repo), "--criteria", "C1", "--json", str(out))
    assert proc.returncode == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert set(report["criteria"]) == {"C1"}
    assert report["criteria"]["C1"]["verdict"] == "PASS"


def test_unknown_criterion_is_rejected(tmp_path):
    repo = _materialize(HARNESS_MOD.REFERENCE, "reject", tmp_path)
    proc = _run_harness("--repo", str(repo), "--criteria", "C9")
    assert proc.returncode == 2
    assert "unknown criteria" in proc.stderr


def test_reference_flag_runs_standalone(tmp_path):
    out = tmp_path / "ref.json"
    proc = _run_harness("--reference", "--json", str(out))
    assert proc.returncode == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert all(v["verdict"] == "PASS" for v in report["criteria"].values())


@pytest.mark.parametrize("criterion", ["C1", "C2", "C4", "C5"])
def test_unsafe_fixture_fails_each_violated_criterion(tmp_path, criterion):
    repo = _materialize(HARNESS_MOD.UNSAFE_FIXTURE, "unsafe", tmp_path)
    report = HARNESS_MOD.certify(repo, [criterion], False)
    assert report["criteria"][criterion]["verdict"] == "FAIL", report["criteria"][criterion]
    assert not report["exit_ok"]
