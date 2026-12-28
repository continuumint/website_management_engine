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
