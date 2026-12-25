# Marketing intake certification

**Result: not certified.** The assessed Marketing Engine fails C1, C4 and C5. Live lead intake must stay off.

This page explains the five checks, how to run them and what Marketing's owner must change.

| Check | Question | `marketing_engine` at `63d82fc` |
|---|---|---|
| C1 | Do concurrent submissions with one key create one lead? | Failed |
| C2 | Do the lead and receipt commit together? | Static pass |
| C3 | Can the inbox read what intake wrote? | Static pass |
| C4 | Does replay stay out of the CRM? | Failed |
| C5 | Does intake stay local? | Failed |

**A static pass means that the source looks right. It does not show that the service behaves correctly.** The assessment was recorded on 2026-12-12 and repeated on 2026-12-23.

## Run the checks

Run these commands from the repository root. The [script](../scripts/certify_marketing_intake.py) only reads the candidate; it never changes it.

```bash
# check a candidate
python website_management_engine/scripts/certify_marketing_intake.py \
    --repo <candidate-repo> --json report.json

# check the built-in example, which must always pass
python website_management_engine/scripts/certify_marketing_intake.py --reference

# run only some checks
python website_management_engine/scripts/certify_marketing_intake.py \
    --repo <candidate-repo> --criteria C1,C4
```

The exit code is 0 only when every selected check passes. `UNKNOWN` counts as a failure. Add `--json` to save the report to a file.

The script has its own tests in [test_marketing_certification_harness.py](../website_management_engine/tests/test_marketing_certification_harness.py).

## What each check looks for

| ID | Criterion | What passes mechanically | What fails |
|----|-----------|--------------------------|------------|
| C1 | Unique dedupe under concurrent same-key submits | A unique index/constraint on the dedupe key (or a conflict-target upsert) found in the candidate schema, so the store rejects duplicates regardless of races. An executed 8-thread same-key probe persisting exactly one row. | A check-then-insert intake (dedupe-check read before the insert) with no unique key and no `ON CONFLICT` upsert anywhere: two racing subscribers both read "no existing row" and both insert. |
| C2 | Atomic receipt | Every durable write of the receive path happens inside one commit boundary or one store call. Executed crash probe leaves zero lead rows without a receipt. | Two or more separate commit boundaries in the receive path, or a crash probe leaving an orphaned lead row. |
| C3 | Inbox retention after commit | The receive path writes a keyspace that defined read functions (list/inbox/replay) also read. Executed readback probe finds the received lead. | The receive path writes to a staging keyspace no reader reads. |
| C4 | Replay exclusion | Every send in the replay call closure is guarded by a `local_only` check, or the closure transmits nothing. Executed replay probe makes zero forward calls in local-only mode. | An unguarded provider dispatch or network call reachable from the replay path. |
| C5 | Local-only intake | Every network-capable call in the receive/forward closure is guarded by `local_only`. Executed intake probe makes zero network calls with `local_only=True`. | An unguarded dispatch to an external endpoint reachable from the intake path, or no local-only mode at all. |

## Static and dynamic results

Every result names how it was reached:

- `static` — AST/source facts extracted from the candidate (file:line
  evidence). Used for candidates whose `receive_lead(context, payload)` gives
  the harness no injectable store/forwarder to probe with.
- `dynamic` — executed probes against a candidate that implements the probe
  contract documented in the harness module docstring: `receive_lead(store,
  partition_key, payload, forwarder, local_only=True)`, a `Store()` with a
  `crash_after_lead` flag, `list_inbox(status=None)`, and a `replay`
  entrypoint routing external sends through `forwarder.send`. The harness
  probes concurrency (C1), crash-atomicity (C2), readback (C3), and recorded
  forward calls in local-only mode (C4, C5).

A check fails if either mode finds a failure. A pass in one mode never hides a failure in the other.

The current Marketing Engine does not accept a test store, so its results are static. The report's "executed probe" line shows one extra observation about its `compute_dedupe_key` function; it does not affect the result.

## Recorded report: Marketing Engine

Candidate `../silvaengine/marketing_engine` at `63d82fc`, recorded 2026-12-12. Exit code 1. The output below is unedited, except that the target path is shortened.

```
CERTIFICATION REPORT — target: silvaengine/marketing_engine
dynamic probes: unavailable (receive_lead(context, payload) exposes no injectable store/forwarder)
executed probe [legacy-dedupe-exec]: {"case_insensitive_reach_same_key": false, "key_len": 85}

C1: FAIL   [mode: static]
  - marketing_engine/handlers/lead_gateway/intake.py:86 — dedupe check reads first: check-then-insert shape
  - marketing_engine/handlers/lead_gateway/intake.py:104 — lead insertion call
  - marketing_engine/handlers/lead_gateway/intake.py:86 — dedupe-key token in intake path: 'dedupe_key = compute_dedupe_key(partition_key, normalized)'
  - marketing_engine/handlers/lead_gateway/intake.py:93 — dedupe-key token in intake path: 'existing = repo.get_by_dedupe_key(partition_key, dedupe_key)'
  - marketing_engine/handlers/lead_gateway/intake.py:108 — dedupe-key token in intake path: 'dedupe_key=dedupe_key,'
  - marketing_engine/handlers/lead_gateway/intake.py:schema — no unique index/constraint and no ON CONFLICT upsert found on the dedupe key anywhere in the candidate repo
  note: static: check-then-insert without a unique constraint loses dedupe under concurrent same-key submits: two races can both read 'no existing row' and both insert.
  note: dynamic probes unavailable: receive_lead(context, payload) exposes no injectable store/forwarder

C2: PASS   [mode: static]
  - marketing_engine/handlers/lead_gateway/intake.py:104 — durable lead row written here; receipt fields come from this same write
  note: static: one store call writes the durable row carrying status and receipt fields; commit is delegated to the store abstraction as a single atomic write.
  note: dynamic probes unavailable: receive_lead(context, payload) exposes no injectable store/forwarder

C3: PASS   [mode: static]
  - marketing_engine/handlers/lead_gateway/intake.py:69 — receive writes ['lead_intake']; reader function(s) [replay_worker] read the same keyspace
  note: static: the committed lead is readable from the store the intake wrote to, not a staging sink
  note: dynamic probes unavailable: receive_lead(context, payload) exposes no injectable store/forwarder

C4: FAIL   [mode: static]
  - marketing_engine/handlers/lead_gateway/intake.py:809 — replay closure calls 'get_crm_provider' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:829 — replay closure calls 'upsert_company' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:854 — replay closure calls 'upsert_contact' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:879 — replay closure calls 'upsert_oppo' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:680 — replay closure calls 'get_crm_provider' in '_write_object_map', guarded-by-local_only=False
  - marketing_engine/integrations/crm/hubspot/client.py:25 — external endpoint constant in the send path: '_HUBSPOT_API_BASE = "https://api.hubapi.com/crm/v3"'
  - marketing_engine/integrations/crm/hubspot/client.py:50 — network stack reachable from the provider tree: 'self._session = requests.Session()'
  - marketing_engine/integrations/ad/openai_ads/adapter.py:127 — external endpoint constant in the send path: 'base_url: str = "https://api.ads.openai.com/v1",'
  note: static: the replay path performs an unguarded external send (provider dispatch or network call)
  note: dynamic probes unavailable: receive_lead(context, payload) exposes no injectable store/forwarder

C5: FAIL   [mode: static]
  - marketing_engine/handlers/lead_gateway/intake.py:809 — receive/forward closure calls 'get_crm_provider' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:829 — receive/forward closure calls 'upsert_company' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:854 — receive/forward closure calls 'upsert_contact' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:879 — receive/forward closure calls 'upsert_oppo' in '_forward_to_crm', guarded-by-local_only=False
  - marketing_engine/handlers/lead_gateway/intake.py:680 — receive/forward closure calls 'get_crm_provider' in '_write_object_map', guarded-by-local_only=False
  - marketing_engine/integrations/crm/hubspot/client.py:25 — external endpoint constant in the send path: '_HUBSPOT_API_BASE = "https://api.hubapi.com/crm/v3"'
  - marketing_engine/integrations/crm/hubspot/client.py:50 — network stack reachable from the provider tree: 'self._session = requests.Session()'
  - marketing_engine/integrations/ad/openai_ads/adapter.py:127 — external endpoint constant in the send path: 'base_url: str = "https://api.ads.openai.com/v1",'
  note: static: a network-capable call is reachable from the intake path with no local_only gate; local-only mode is not enforced (or does not exist).
  note: dynamic probes unavailable: receive_lead(context, payload) exposes no injectable store/forwarder

OVERALL: FAIL
```

The executed probe compares the keys for one email address written in different letter case. It is informational and does not affect the result.

## Recorded report: built-in example

Recorded 2026-12-12 with `--reference`. Exit code 0.

```
CERTIFICATION REPORT — target: <temporary folder>
dynamic probes: available

C1: PASS   [mode: dynamic]
  - intake.py:78 — dedupe check reads first: check-then-insert shape
  - intake.py:89 — lead insertion call
  - intake.py:24 — unique constraint on dedupe key: '"UNIQUE(partition_key, dedupe_key))"'
  - probe:concurrent-8-same-key — 1 row(s) persisted, 7 duplicate responses, 0 errors
  note: static: duplicate submissions are rejected by the store's own constraint (or conflict-target upsert), so concurrent same-key submits produce one row.

C2: PASS   [mode: dynamic]
  - intake.py:89 — durable lead row written here; receipt fields come from this same write
  - probe:crash-between-row-and-receipt — crash simulated=True; 0 lead row(s), 0 without receipt
  note: static: one store call writes the durable row carrying status and receipt fields; commit is delegated to the store abstraction as a single atomic write.

C3: PASS   [mode: dynamic]
  - intake.py:77 — receive writes ['lead_intake']; reader function(s) [list_inbox, replay] read the same keyspace
  - probe:inbox-readback — 1 row(s) readable after commit; received lead visible=True
  note: static: the committed lead is readable from the store the intake wrote to, not a staging sink

C4: PASS   [mode: dynamic]
  - intake.py:110 — replay closure calls 'forwarder.send' in 'replay', guarded-by-local_only=True
  - probe:replay-local-only — replay in local-only mode made 0 forward call(s)
  note: static: every replay-path send is gated by a local_only check

C5: PASS   [mode: dynamic]
  - intake.py:95 — receive/forward closure calls 'forwarder.send' in 'receive_lead', guarded-by-local_only=True
  - probe:intake-local-only — receive in local-only mode made 0 network call(s)
  note: static: every intake-path send is gated by a local_only check

OVERALL: PASS (every checked criterion passed)
```

The unsafe fixture shipped alongside (`UNSAFE_FIXTURE` in the harness) fails
C1 (8-row race in the executed probe), C2 (orphaned row under the crash
probe), C4, and C5; `test_marketing_certification_harness.py` pins both
directions without needing the legacy repo present.

## What Marketing's owner must change

Line numbers refer to `63d82fc`.

1. **C1 — add the unique key and upsert.** Add a UNIQUE constraint on
   `(partition_key, dedupe_key)` to the `lead_intake` table in both backends
   (`models/postgresql/lead_intake.py` currently declares only a non-unique
   `Index` at line 51-54; the DynamoDB model has no uniqueness either), and
   switch `receive_lead`'s persistence to a conflict-target upsert
   (`INSERT ... ON CONFLICT (partition_key, dedupe_key) DO NOTHING` /
   conditional `PutItem`). The current read at `intake.py:92-93` before the
   insert at `:104` remains as a fast path only.
2. **C4/C5 — introduce a local-only mode and gate every send.** The engine has
   no `local_only` switch: `replay_worker` (intake.py:343) calls
   `forward_lead`, which reaches `_forward_to_crm` (intake.py:796) →
   `get_crm_provider()` (intake.py:809) → the HubSpot client
   (`integrations/crm/hubspot/client.py:25,50`), unconditionally. Thread a
   `local_only` flag from the engine config into `forward_lead`,
   `replay_worker`, `_write_object_map`'s provider call, and the provider
   dispatch; a local-only run must skip provider calls entirely instead of
   selecting a provider.
3. **C2/C3 already hold** at the intake layer because `receive_lead` writes
   the durable `lead_intake` row in a single store call and `replay_worker`
   reads the same keyspace. Keep the receipt fields on that same row write if
   the repo layer ever splits writes, so the atomicity never regresses.

## Limits of these checks

- Static verdicts on an un-modifiable candidate cannot execute its code, so
  C1's static FAIL is structural (schema fact + check-then-insert shape),
  corroborated dynamically only on candidates exposing the probe contract.
- The `local_only` guard detection is syntactic: a send inside an `if`
  mentioning `local_only` counts as guarded. Candidates with obfuscated
  gating need manual review; UNKNOWN is deliberately possible.
- The harness never modifies the candidate repo; it reads sources and runs
  probes only on candidates that accept injected stores/forwarders.
