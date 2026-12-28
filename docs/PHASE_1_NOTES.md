# Phase 1 task notes

Notes recorded as each Phase 1 task is verified against the
acceptance register. The offline SQLite fixture is used for the
unit-level invariants. The PG certification continues to require
the live PostgreSQL.

## T1-05: restricted inbox / detail / count / export

Acceptance IDs C3, C4, C5, LEAD-04, LEAD-06.

Existing tests in `website_management_engine/website_management_engine/tests/test_native_marketing.py`
cover the scope:

- `test_inbox_requires_explicit_person_and_site_grant`: foreign tenant denial, other-site denial, revocation.
- `test_contact_access_is_audited_and_revocation_is_enforced`: foreign site denial, no PII in audit, contact only when granted, revocation.
- `test_native_store_replays_and_rejects_changed_payload`: replay returns the original; changed payload refused.

`resolve_marketing_lead`, `resolve_marketing_leads`, and the protected
contact accessor on `MarketingLeadType` enforce the scope at the
service boundary. No additional code is required to meet the T1-05
acceptance IDs.

## T1-11: stop/restart, restore, RPO/RTO, retention

Acceptance IDs LEAD-03, LEAD-04, LEAD-05, OPS-03, P1-02, P1-04.

- LEAD-03 and LEAD-05 covered offline by `tests/phase_1_acceptance.rs` in
  `website_management_agent_system`:
  `lead_05_e_lead_02_a02_lost_response_recovers_by_the_same_key_after_restart`
  exercises drop-intake-response, restart, get, reconcile and retry.
  Asserts one durable receipt, no second receipt on retry.
- LEAD-04 covered by `test_native_marketing.py` in
  `website_management_engine`:
  `test_native_submission_without_external_connection`.
- OPS-03, P1-02, P1-04 require a live-stack run that interrupts gateway,
  database and worker at each write boundary, restores an isolated
  backup with outstanding work, and measures RPO/RTO. This run was
  blocked on 2026-12-28 because the Docker daemon was down.

Recovery targets and timing:

- RPO ≤ 15 minutes (Phase 0 decision recorded in
  `website_management_platform/docs/PHASE_0_DECISIONS.md`, B6).
- RTO ≤ 4 hours (same source).

Receipt-latency threshold not yet recorded; deferred to B6 (Privacy
and operations) when live marketing latency data is available.

The Phase 0 deployment evidence at
`website_management_platform/docs/PHASE_0_DEPLOYMENT_EVIDENCE.md`
already records the timed restore rehearsal (1.9 s for the wme
database) and the isolated rebuild (110 s from a clean image cache).
The full OPS-03 acceptance requires a live-stack drill with
interruption at every write boundary.

Reviewer slot: human sign-off on the OPS-03 live-stack drill when the
Docker daemon returns. The offline evidence and timing targets are
recorded above.
