# AGENTS.md — `website_management_engine`
> Shared baseline: see [CODING_STANDARDS.md](CODING_STANDARDS.md).

Guidance for AI coding agents and developers. The [development plan](docs/DEVELOPMENT_PLAN.md) is authoritative for scope, phase status, and verification. The [operations runbook](docs/OPERATIONS_RUNBOOK.md) is authoritative for environment setup and reconciliation procedures. The [marketing certification doc](docs/MARKETING_CERTIFICATION.md) is authoritative for the live-intake gate (C1–C5). The architecture lives in [`project_drafts/multi_tenant_website_management/multi-tenant-website-management-architecture.md`](../project_drafts/multi_tenant_website_management/multi-tenant-website-management-architecture.md) (v5) and supersedes older drafts.

The companion packages are the [Agent system](../website_management_agent_system/docs/DEVELOPMENT_PLAN.md), the [Workbench](../website_management_workbench/docs/DEVELOPMENT_PLAN.md), and the [Identity engine](../website_management_identity_engine/docs/DEVELOPMENT_PLAN.md). Update the three peer plans when an engine contract change ripples; the workbench re-mirrors the schema snapshot, the agent updates its typed ops, and the identity bridge consumes the engine's partition model.

## What this repo is

A GraphQL system of record for the multi-tenant website-management platform. It stores website configuration, assistant sessions, lead handoff metadata, content versions, human decisions, release records, analytics evidence, and social intent. PostgreSQL is the only backend. **No lead contact database, no campaign domain, no model calls, no provider calls. The Agent decides; the Engine persists and guards.** The Marketing Engine owns lead PII, local inbox/receipts, ad drafts and approvals, spend policy, execution and reporting — the engine never stores email/phone/transcript fields.

Phases 0–8 are code-complete and PostgreSQL-certified locally as of 2026-12-15 (`master` @ `efc889d`). Live deployment is blocked on three owner gates tracked in [`OWNER_HANDOFF.md`](../OWNER_HANDOFF.md) and on the live Marketing local-only intake certification recorded in `MARKETING_CERTIFICATION.md`.

## Setup

```bash
pip install -e ".[dev]"
```

The dev extra adds pytest, the lint/format tooling, and the database-test helpers. Dependencies include Graphene, SQLAlchemy, Alembic and psycopg2. PostgreSQL 16 is the only supported backend; the engine refuses to fall back to a different store.

```bash
docker run -d --name wme-pg \
  -e POSTGRES_USER=wme -e POSTGRES_PASSWORD=wme-local -e POSTGRES_DB=wme \
  -p 5432:5432 postgres:16
```

## Testing

Two pytest modes. Both must pass before merging.

**Offline suite.** `python -m pytest website_management_engine/tests -q` — manifests and schema surface, state machines, decision guards, policy hash and immutability, actor resolution, repository registry, the schema-level allow-list, production actor policy, migration chain, RLS list coverage, retention/refresh flows. Skipped cases are labelled; nothing in this mode proves durability.

**Database suite.** `TEST_DATABASE_URL="postgresql+psycopg2://wme:wme-local@localhost:5432/wme" python -m pytest website_management_engine/tests -q` — additionally migrates to head, checks composite keys and RLS on every table, creates a `wme_runtime` role with `NOSUPERUSER NOBYPASSRLS`, drives `website_management_graphql` as that role for two tenants, and races guarded writes from two independent worker processes. Never run against a shared database or any inventory/financial data. Evidence: 179 passed, 15 warnings, 11.57s on 2026-12-12.

**Marketing intake harness** lives at `scripts/certify_marketing_intake.py` and is exercised by `tests/test_marketing_certification_harness.py`. Run with `--reference` against the in-tree compliant fixture (must always report PASS), and against any candidate repo with `--repo <path>`. Exit 0 only when every checked criterion reports PASS; UNKNOWN counts as failure.

**Known issues to keep tracked:**
- `test_phase_1_acceptance.py` requires `WMS_CONTENT_DRAFT_ACTOR` env behaviour; default `agent-or-human` must keep prior behaviour and `person-only` must deny agent principals (E-AUTH-01).
- 8-thread same-key probe must persist exactly one `lead_handoff` row (E-LEAD-01); if it ever persists more than one, the engine's UNIQUE/ON CONFLICT upsert has regressed.
- The `handoff-retention` job (`rules/handoff_retention.py`) is registered paused (`JOB_REGISTRY` `enabled=False`); any test that flips it on without an explicit owner decision is a regression.

## Layout

```text
website_management_engine/
  main.py                          # deploy() manifest; WebsiteManagementEngine; dispatch_graphql
  schema.py                        # Query and Mutations registration
  handlers/config.py               # PG-only Config; wme_ prefix; session and RLS lifecycle
  models/postgresql/               # SQLAlchemy models, file per entity
  models/repositories/             # dispatch.get_repo boundary; postgresql repos
  queries/ mutations/ types/       # tenant-scoped reads; guarded writes
  rules/                           # state machines, handoff_retention, session_expiry, receipt_reconciliation
  services/                        # decisions, handoff, authority, policy, reporting
  utils/                           # actors, errors, normalization, rls
  website_management_engine/tests/ # offline + database acceptance suites
migration/alembic/versions/        # 0001..0007 (lead pilot, RLS, content, release, locale, improvement, social)
docs/                              # DEVELOPMENT_PLAN.md, OPERATIONS_RUNBOOK.md, MARKETING_CERTIFICATION.md, ANALYSIS_AND_KICKOFF.md
scripts/                           # certify_marketing_intake.py, export_graphql_schema.py
schema_snapshot.graphql            # pinned v0.7 SDL; drift-tested
```

## Non-negotiable invariants

1. **Tenant isolation.** Every query is scoped by `partition_key = endpoint_id#part_id` with RLS as the backstop. A new table goes in `utils/rls._RLS_TABLES` and a migration enabling its policy; `create_rls_policies` fails hard when an expected policy is absent (no warn-and-continue).
2. **No contact-PII anywhere** (E-PII-01). No email, phone, transcript or contact-detail column or payload in any website table, event, log, metric, or analytics fixture. PII lives in the Marketing Engine. This is enforced by `test_E02_no_contact_pii_columns_anywhere` and the wave-16 PII redaction acceptance suite.
3. **Stable-key concurrent handoff** (E-LEAD-01). `lead_handoff` has a `UNIQUE (partition_key, stable_key)` constraint and the persistence is `INSERT ... ON CONFLICT (partition_key, stable_key) DO NOTHING` (or conditional `PutItem` for the DynamoDB compatibility surface). An 8-thread same-key probe must persist exactly one row.
4. **Atomic receipt.** `receive_lead` writes the durable `lead_handoff` row and the receipt fields in one store call; a crash probe leaves zero orphan rows. The receipt rides on the same row write — splitting writes is a regression.
5. **Inbox retention after commit.** `receive_lead` writes the same keyspace the `replay_worker` reads; moving either to a staging keyspace is a regression.
6. **Fenced semantics** for deploy and social. One deploy claim per deploy run, one publication claim per `(version, destination)`. `beginDeployRun` / `beginSocialPublication` return the fence token once; the engine stores only the hash. Every fenced mutation (`renewDeployLease`, `completeDeployRun`, `appendProviderDeployment`, `recordSocialPublicationObservation`, `reconcileSocialPublication`) passes the token through `check_fence`, which raises `FORBIDDEN` on hash mismatch. Lease expiry alone never proves a write failed — the run parks in `pending_reconciliation`.
7. **Published policy versions are immutable.** Changes are new versions; a hash mismatch is a hard stop. `AssistantConfigVersionType` records the immutable approved runtime configuration and is written only by `putAssistantConfigVersion`.
8. **Two-tenant certification is the contract.** Every tenant table has RLS enabled AND forced, verified by `tests/test_postgres_certification.py` and the wave-16 `E-TEN-01` suite. The runtime role is `wme_runtime` with `NOSUPERUSER NOBYPASSRLS`; superusers must never issue runtime queries.
9. **Repository boundary.** Never import a backend model directly in a resolver or mutation. Resolve through `models/repositories/dispatch.get_repo`.
10. **Schema snapshot discipline.** `schema_snapshot.graphql` is byte-deterministic across rebuilds and pinned to engine commit `b88d40db9d994c6427bbbb03b6e9afcf86665cfa` (v0.7 SHA-256 `b045740117bdbe8aba8fd296cb8bd4ef513dce539405876138c6b22313427fcc`). Drift test fails CI. v0.8 landed additively (`insightEvidenceForInsight`); any future change is additive or comes with an explicit migration and a new snapshot SHA.
11. **Actor policy.** `WMS_CONTENT_DRAFT_ACTOR` (`agent-or-human` default, `person-only` strict) is validated server-side on `putContentDraft`. The frozen `HUMAN_DECISION_MUTATIONS` set (`putAssistantConfigVersion`, `activateAssistantConfig`, `recordContentDecision`, `acceptEnhancementProposal`, `linkSocialAccount`) is denied to agent/scheduler principals. Caller-supplied `user_id`, `endpoint_id`, `part_id`, `partition_key` or any other identity claim is refused on disagreement with gateway claims.

## Implementation rules

**Writes and audit.**
- Every guarded write passes `_transition=` to `insert_update`, or `transition=` to `apply_transition`, which also runs the repository's `before_commit` hook so the audit row commits in the same transaction. Never call `record_transition` from a mutation.
- Every list-query argument must be applied in the repository's `list_query`.
- A lost claim or redelivery race replays the stored row rather than surfacing a raw IntegrityError. Re-state the RLS tenant first with `utils/rls.restate_tenant`; pool checkin wipes `app.tenant_id`.
- Replay metadata such as `replayed` is transient and is not a database column.

**GraphQL surface.**
- JSON output fields are `JSONCamelCase()` instances; a bare class is silently dropped by graphene. Contract-name JSON whose keys must survive (e.g. spec `metricParameters`, edition manifests) uses `JSONVerbatim` in `types/scalars.py`.
- JSON inputs use `JSONScalar`; callers declare `JSONString` and send JSON-encoded strings.
- Business conditions raise the typed errors in `utils/errors.py` with `[WME_<CODE>]` messages. Transport errors stay distinct.

**Identity.**
- In strict postures (`ACTORS_FROM_PRINCIPAL`, `PRODUCTION`, `IDENTITY_FALLBACK=deny`), `website_management_graphql` runs `utils/actors.enforce_server_side_identity` first. Unauthenticated requests are refused (`[WME_UNAUTHENTICATED]`); forgery is refused (`[WME_IDENTITY_FORGERY]`). Agreeing fields are overwritten from claims.
- Pooled connections are rolled back and `RESET ALL`ed on checkin via `utils/rls.install_pool_reset`, so a stale `app.tenant_id` never reaches the next request.

**Migrations.**
- `0001` creates its foundation tables; each later revision creates its own. Every table has a composite `(partition_key, <uuid>)` primary key.
- `models/postgresql/__init__.py` loads `entity_models` lazily so the table prefix is set before names are fixed. Import `entity_models` explicitly after configuring the prefix.
- Never apply a migration to a shared database without owner approval. See [the migration table](docs/DEVELOPMENT_PLAN.md) for what each revision adds.

**Reporting and retention.**
- `handoff-retention` (`rules/handoff_retention.py`, `HANDOFF_RETENTION_JOB_NAME = "handoff-retention"`, schedule `0 3 * * *`) is registered paused. `DEFAULT_RETENTION_DAYS = {"Received": 90, "Failed": 180, "Cancelled": 90}` is configuration the job accepts, never hard behaviour. Enabling the job is an explicit deployment decision per tenant.

## Working conventions

- Follow `CODING_STANDARDS.md` for lint, format and CI; this file does not duplicate those rules.
- Stage files by name; never `git add -A`.
- After every contract commit, regenerate `schema_snapshot.graphql` via `scripts/export_graphql_schema.py` and notify the workbench to re-mirror `src/gql/engine-schema.graphql`.
- Open a wave only after the matching plan section's done-when evidence is executable. Add the new acceptance scenario in the wave that lands it (see `PHASE_1_FINAL_STATE.md` for the wave-16 pattern).
- Record a session bookmark against the engine commit the wave shipped against; the workbench and agent track the same SHA in their contract mirrors.
