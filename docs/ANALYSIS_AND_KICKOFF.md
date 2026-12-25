# Website Engine: analysis and kickoff, phases 0 and 1

> **Dated record, December 10, 2026.** This analysis planned the first work packages, before any code existed. File names marked "proposed" and the test commands in section 7 are the intentions of that date; some were built under other names. Phases 0 and 1 were delivered on 2026-12-11. For current facts, read the [development plan](DEVELOPMENT_PLAN.md), [operations runbook](OPERATIONS_RUNBOOK.md) and [AGENTS.md](../AGENTS.md).

**In short:** the work was split into ten slices, from the gateway contract to receipt reconciliation. Two gates needed an outside owner: a restricted database role and a certified local-only intake in Marketing. **Both are still open.**

**Based on** version 1.0 of the plan and [architecture v5](../../../project_drafts/multi_tenant_website_management/multi-tenant-website-management-architecture.md). The reference code, `abacusipllc/supplier_rating_engine`, is outside this repository and was only read.

## 1. Purpose

This artifact decomposes engine work packages E-00 (Contracts), E-01 (Isolation), E-02 (Lead records) and E-03 (Pilot operations) into implementable slices. Each slice names owning paths, its contract surface, its external dependency, and the acceptance evidence that closes it. Phases 0–1 produce no UI and no runtime. The deliverable surface is the service manifest, a versioned GraphQL schema snapshot, the migration chain, RLS, repositories, guarded mutations, and job/reconciliation logic. The Workbench and the public assistant consume these contracts only after they exist, so the schema snapshot is the first consumer-facing artifact, not the screens.

## 2. Scope derived from the plan

The plan's backlog table (§8) fixes the phase 0–1 work:

| Package | Phase | Done when (plan §8) |
|---|---|---|
| E-00 Contracts | 0 | Owners accept tenant and service contracts; unresolved gates visible |
| E-01 Isolation | 0–1 | Two-tenant runtime-role tests and migration/rollback checks pass |
| E-02 Lead records | 1 | Stable handoff and recovery work without storing contact PII |
| E-03 Pilot operations | 1 | Restart/restore tests pass with Marketing local-only evidence |

The entity delivery table (§4) puts ten entities in phases 0–1: the Lead pilot row delivers Tenant, Site, AssistantConfigVersion, AssistantSession, MarketingConnection, LeadHandoff; the Lead pilot foundation row delivers StateTransition, OperationAttempt, OutboxEvent, MonitoringEvent. Everything else (Content, human review, Release, Locale/SEO, Measurement, Social, Provisioning entity families) is E-05 and later and out of scope here.

## 3. Slice decomposition

Phase numbering in slice IDs is local to this artifact. Order in §7 is execution order.

### S0-1 — Gateway proof and service manifest (E-00)

- **Owning paths:** `website_management_engine/main.py`, `website_management_engine/handlers/config.py`, `pyproject.toml`.
- **Contract surface:** service `wme`, class `WebsiteManagementEngine`, method `website_management_graphql`, authenticated POST dispatch through `silvaengine_gateway`. `Config` singleton with `DB_BACKEND=postgresql` and `WME_TABLE_PREFIX = "wme_"` (plan §3).
- **Hard dependency:** the plan itself marks the gateway integration as unverified ("Confirm exact gateway initialization, dispatch return type, GraphQL error handling, secret resolution, and principal fields before implementing the manifest", plan §3). This is an owner sign-off gate, not a code task.
- **Acceptance evidence:** a dispatch fixture test proving `website_management_graphql` accepts a signed POST, derives principal fields, and returns the gateway's expected body shape; no live endpoint required.
- **Verification target:** `pytest website_management_engine/tests/test_gateway_dispatch.py` (proposed; named concretely in §7).

### S0-2 — Versioned schema snapshot and shared fixtures (E-00)

- **Owning paths:** `website_management_engine/docs/schema_snapshot.graphql` (proposed), `scripts/export_graphql_schema.py` (proposed), `website_management_engine/schema.py` (proposed), `website_management_engine/tests/test_schema_snapshot.py` (proposed).
- **Contract surface:** the phase 0–1 operation groups from plan §5 (Sites/configuration; Sessions/handoffs) plus the stable error codes from architecture §13.1 (`FORBIDDEN`, `TENANT_SCOPE_INVALID`, `REVISION_CONFLICT`, `INVALID_TRANSITION`, `TENANT_SECRET_REQUIRED`). Content, release, analytics, and social groups appear in the SDL only as staged-by-phase additions, never as stubs.
- **Pattern carried over:** the supplier engine pins a committed SDL and fails CI on drift, with regeneration by script (`supplier_rating_engine/scripts/export_graphql_schema.py`, `supplier_rating_engine/tests/test_schema_snapshot.py`).
- **Acceptance evidence:** snapshot byte-deterministic across rebuilds; snapshot covers every phase 0–1 mutation the slices below implement; fixtures contain request/response examples with no PII.
- **Verification target:** `pytest website_management_engine/tests/test_schema_snapshot.py`.

### S0-3 — Role/action matrix and principal policy (E-00)

- **Owning paths:** `website_management_engine/utils/actors.py` (proposed), schema mutation guards.
- **Contract surface:** day-one roles from architecture §8 (operator, tenant editor, tenant approver; pilot allows one person holding several). Actor kind policy: gateway-derived `partition_key = "{endpoint_id}#{part_id}"`; `agent:`/`scheduler:` principals are denied every human decision endpoint; visitors are not principals at all and authorize nothing beyond an exact confirmed revision. No mutation accepts `approved_by` or a client-supplied partition (plan §5).
- **Acceptance evidence:** forged-actor and agent-at-human-endpoint cases rejected with stable error codes (plan E-AUTH-01, part of the contract phase; runtime enforcement tested in S1-1).
- **External dependency:** owner sign-off on the role list (architecture §8, "Phase 1 authorization schema").

### S0-4 — Marketing Engine gap register (E-00 output, external gate)

- **Owning paths:** a register document inside this project's `docs/` (proposed); no code.
- **Content:** the plan §6 list of what the Marketing Engine owner must provide before E-03 can close: source/policy-aware local-only intake with explicit exclusion from replay, unique tenant-scoped transport idempotency key, conflict on changed confirmed payload, atomic lead-plus-receipt commit, authorized receipt lookup, durable retention with restricted inbox/export, redacted auditing, notifications without PII, backup and restore.
- **Why it is a gate and not work:** the plan states intake must not be enabled by flagging the legacy operation ("Do not enable intake against the unsafe legacy operation by adding an unverified `local_only` flag to a request", plan §6). The companion agent plan confirms the inspected `receive_lead` path can replay staged leads to CRM (`website_management_agent_system/docs/DEVELOPMENT_PLAN.md` §4.3). The Workbench plan blocks enablement until the same list is certified (`website_management_workbench/docs/DEVELOPMENT_PLAN.md`, enablement gate line). This engine can implement E-02 records and guards, but E-03 exit evidence requires the Marketing Engine owner's observed behavior.
- **Acceptance evidence:** register lists each required capability, its owning service, and its unresolved/open status with owner names assigned per plan §10.

### S1-1 — PostgreSQL foundation, migrations, and RLS (E-01)

- **Owning paths:** `website_management_engine/models/postgresql/base.py`, `website_management_engine/utils/rls.py`, `website_management_engine/utils/actors.py` at runtime, `migration/versions/`, `migration/alembic/env.py` (all proposed, mirroring the reference layout in plan §3).
- **Contract surface:** every tenant table carries `partition_key`, stable UUID, UTC timestamps, server-derived `created_by`/`updated_by`, and integer `revision` on mutables (plan §4). Composite tenant-scoped foreign keys `(partition_key, <parent>_uuid)` on every child. RLS enabled, forced, and installed per table against `app.tenant_id` with a runtime role that is neither owner, superuser, nor `BYPASSRLS` (plan §5; architecture §14).
- **Pattern carried over and corrected:** the reference enables and forces RLS per table with a `tenant_isolation` policy in migration `0019_enable_rls_policies.py` and in `supplier_rating_engine/utils/rls.py`. Two corrections are mandatory per architecture §20.1 and §14:
  1. The reference `create_rls_policies` catches policy-installation errors and logs a warning (`supplier_rating_engine/utils/rls.py` lines 102–103). The new engine must fail initialization and migration when an expected policy is absent.
  2. The reference `set_rls_context` uses connection-level `SET` so context survives mid-request commits (`rls.py` lines 58–72). The architecture allows this inherited behavior only if context is reset and cleared at every transaction boundary; prefer transaction-local `SET LOCAL` where resolver semantics permit, and test pooled connection reuse A then B (E-TEN-01).
- **Acceptance evidence:** plan validation IDs E-TEN-01 (foreign-tenant IDs, joins, pagination, caches, job claims, connection reuse disclose nothing) and E-AUTH-01 rejection cases, both run under the constrained runtime role against real PostgreSQL. Plan §9 excludes SQLite and mocks from certifying RLS.
- **External dependency:** an owner-assigned runtime role and migration credential (plan §10 owner list).
- **Verification targets:** pytest-postgresql fixtures running each engine test database as a non-owner role; migration check `alembic upgrade head` then `alembic downgrade -1` then `alembic upgrade head`; a policy audit asserting every `_RLS_TABLES`-equivalent table has an enabled, forced policy on the live database.

### S2-1 — Tenancy and configuration records (E-02)

- **Owning paths:** `website_management_engine/models/postgresql/tenant.py`, `site.py`, `assistant_config_version.py`, `marketing_connection.py` with matching `_repo.py` files (proposed).
- **Contract surface:**
  - `Tenant`: gateway identity mapping only; created after the control plane provisions the Part-Id (architecture §4). Status field; no contact PII requirement.
  - `Site`: tenant FK; canonical origin, allowed locales, source locale, authority mode (`git-shadow` per architecture §15.2), published config version pointer.
  - `AssistantConfigVersion`: approved knowledge scope, allowed lead fields, per-locale AI disclosure and consent text versions, allowed tools, model provider/model/terms version, session expiry policy; immutable once approved (architecture §3.1).
  - `MarketingConnection`: mapped endpoint, mapped partition, contract version, allowed operations, readiness evidence; site FK. Membership in the website does not grant Marketing lead PII or ad authority (plan §6).
- **Contract dependency:** Marketing Engine names, payload, and scoped readiness come from the S0-4 register, not from invention.
- **Acceptance evidence:** composite FK violations across partitions rejected; config version immutable after approval; connection readiness projection reflects only recorded evidence. Maps to E-TEN-01 and plan §5 "activate only after pilot gates".

### S2-2 — Session and handoff records with guards (E-02)

- **Owning paths:** `website_management_engine/mutations/assistant_session.py`, `mutations/lead_handoff.py`, `models/postgresql/assistant_session.py`, `lead_handoff.py` (proposed).
- **Contract surface:**
  - `AssistantSession`: opaque token hash (not the token), site and config-version pin, expiry, bounded task references, ownership enforced on resume and on submit.
  - `LeadHandoff`: `submission_key`, tenant-secret HMAC `confirmed_payload_hmac`, `consent_policy_version`, `remote_receipt_reference`, `recovery_state` (exactly the plan §4.1 attributes). Recovery state machine from plan §7: `Prepared → Submitting → Received | PendingReconciliation | Failed`, with `Cancelled` and explicit safe recovery to `Prepared`.
  - Guards: handoff writes require a live unexpired session owned by the gateway principal; the visitor never supplies tenant, connection, or session selectors; the confirmed revision binds the key; a key reuse with a changed payload is a conflict.
- **Acceptance evidence:** E-LEAD-01 and E-LEAD-02 behavior at the record level: concurrent same-key retries resolve to one handoff outcome, change-of-payload conflicts, timeout and crash produce honest `PendingReconciliation`, and no handoff table, event, log, or fixture ever carries contact fields or transcripts (E-PII-01). Website Engine keeps zero contact PII by construction.
- **External dependency:** the idempotency-key and receipt-lookup semantics of the Marketing local-only contract (S0-4). The engine can commit handoff metadata independently and reconcile later without it, which is what makes the dependency a gate on E-03 rather than on E-02.

### S2-3 — Outbox and evidence foundation (E-01 "Lead pilot foundation")

- **Owning paths:** `website_management_engine/models/postgresql/state_transition.py`, `operation_attempt.py`, `outbox_event.py`, `monitoring_event.py` (proposed).
- **Contract surface:**
  - `StateTransition`: append-only prior/new state with actor kind and correlation.
  - `OperationAttempt`: durable dispatch intent with dedupe key, lease/fence, retry count, deadline.
  - `OutboxEvent`: inserted in the same transaction as the domain change; dedupe key scoped by partition, operation, subject hash (plan §7; architecture §13.3).
  - `MonitoringEvent`: tenant/site/trigger/subject/generation dedupe; detects, never approves (architecture §17.1).
- **Reference status:** the supplier engine has no outbox. A search for `outbox` across `abacusipllc/supplier_rating_engine` returns no matches. The pattern to reuse is SH-02's idempotent replay and uncertain-write reconciliation (`supplier_rating_engine/docs/SH02_SHARED_RECORDS_DESIGN.md` §2): same key plus same content hash replays idempotently, same key plus different hash becomes an uncertain candidate that only reconciliation resolves. The WME outbox is new design informed by that guard set, not copied code.
- **Acceptance evidence:** domain change, audit row, and outbox row commit atomically; a crashed worker leaves a resumable `OperationAttempt`; a submitted-then-crashed handoff is discoverable from local evidence alone (E-LEAD-02).

### S3-1 — Readiness projection and operator health (E-03)

- **Owning paths:** `website_management_engine/queries/marketing_connection.py`, `queries/lead_handoff.py`, `queries/monitoring_event.py` (proposed).
- **Contract surface:** a readiness projection computed from recorded evidence only, per plan §8 E-03 "no competing domain" concern; health counts for pending/failed/unknown handoffs by site. No green indicator without evidence (companion Workbench plan line: "A green connection indicator is not proof of these capabilities").
- **Acceptance evidence:** readiness shows blocked when any Marketing contract item in S0-4 is unverified; health surface exposes pending reconciliation counts without PII.

### S3-2 — Expiry, retention, and receipt reconciliation jobs (E-03)

- **Owning paths:** `website_management_engine/rules/session_expiry.py`, `rules/handoff_retention.py`, `rules/receipt_reconciliation.py`, `queries/receipt_reconciliation.py` (proposed).
- **Contract surface:** session expiry per `AssistantConfigVersion` policy; idempotent scheduled jobs seeded paused; reconciliation looks up the mapped tenant receipt by the original key, records `Received` or `Failed`/`PendingReconciliation` honestly, and never mints a new key on reconnect (plan §6; architecture §21.1 recovery limits). Tenant-secret HMAC fingerprint; key material never stored in plaintext.
- **Acceptance evidence:** E-LEAD-02 full cycle (gateway timeout, worker crash, restore) reconciles without a CRM call in the acceptance run; E-PII-01 for events, logs, and metrics; restart/restore drill per plan §8 E-03 done-when. Depends on the Marketing Engine owner's certified receipt lookup; until then these jobs are tested against fixture receipts only and E-03 cannot exit.

## 4. Entity coverage cross-check

Every phase 0–1 entity from the plan's §4 delivery table appears in a slice above:

| Plan entity | Slice |
|---|---|
| Tenant | S2-1 |
| Site | S2-1 |
| AssistantConfigVersion | S2-1 |
| AssistantSession | S2-2 |
| MarketingConnection | S2-1 |
| LeadHandoff | S2-2 |
| StateTransition | S2-3 |
| OperationAttempt | S2-3 |
| OutboxEvent | S2-3 |
| MonitoringEvent | S2-3 |

`CitationReport`, sitemap, `llms.txt`, and hreflang output are read models/artifacts outside any phase 0–1 slice. Website campaign and lead-contact tables are excluded by plan §4; no slice introduces either.

## 5. Reference reuse and rejections

Patterns verified in `abacusipllc/supplier_rating_engine` (all files listed were opened during this analysis):

**Carries over**

- **Repository boundaries.** File-per-entity PostgreSQL models under `supplier_rating_engine/models/postgresql/`, per-entity repositories under `models/repositories/postgresql/`, and backend dispatch through `get_repo(entity_type)` in `models/repositories/dispatch.py`. The WME plan §3 adopts the same layout under `wme` names. One deliberate change: the WME plan says reject unsupported backends outright, so the registry shape stays but the DynamoDB register path does not; `postgresql` is the only backend accepted (`DB_BACKEND=postgresql`, plan §3).
- **Repository isolation of resolvers.** SH-02's rule that no resolver or mutation imports a backend model directly (`supplier_rating_engine/docs/SH02_SHARED_RECORDS_DESIGN.md` line "All persistence works ... neither resolver nor mutation may import a backend model directly").
- **RLS approach.** Table list enumerated once, then per-table `ENABLE`/`FORCE ROW LEVEL SECURITY` plus a `tenant_isolation` policy keyed on `current_setting('app.tenant_id', true)` — seen in both `migration/alembic/versions/0019_enable_rls_policies.py` and `supplier_rating_engine/utils/rls.py`. Every new table enables its own policy rather than only an init-time pass (SH-02 §1). The WME reuses this mechanism with the two corrections in S1-1.
- **Actor resolution from gateway principal.** `resolve_actor` in `supplier_rating_engine/utils/actors.py` derives the ledger actor from `info.context["user_id"]`, rejects a person-supplied `updated_by` that differs from the principal, and records `on_behalf_of` for agent/scheduler principals. `enforce_rbac` with an explicit allowlist and fail-closed person roles is the shape for the WME role/action matrix. The setting defaults must be on in the new engine, where the reference defaults them off.
- **Schema snapshot contract.** Committed SDL plus a drift-failing test and a regeneration script (`scripts/export_graphql_schema.py`, `tests/test_schema_snapshot.py`).
- **Idempotent replay and uncertain writes.** SH-02 §2 guard set (role, tenant, parent ownership, expected revision/generation, idempotency with content hash, attributed actor) and the uncertain-candidate reconciliation rule map directly onto `OperationAttempt`, `LeadHandoff` recovery, and the outbox dispatcher contracts.
- **Gateway deploy manifest.** The `deploy()` hook returning the service/class/function manifest with action names (`supplier_rating_engine/main.py` lines 19–120) is the pattern the `wme` manifest follows; the manifest content (action names, `wme`, `WebsiteManagementEngine`, `website_management_graphql`) is entirely new.
- **Migration environment.** `migration/alembic/env.py` with prefixed tables via a configured `Base.table_prefix` and an isolation-friendly version table parameter (`SRE_ALEMBIC_VERSION_TABLE`). The prefix becomes `wme_`.

**Does not carry over**

- **Supplier entities.** All of `models/postgresql/{supplier,rating_case,score_revision,...}.py` and the `_RLS_TABLES` contents in `rls.py` are supplier-domain; the WME table list is the ten phase 0–1 entities plus later families only.
- **Supplier role model.** The qa-lead/reviewer/analyst/viewer policy and the supplier-specific `AGENT_ALLOWED` / `REVIEWER_REFINED` allowlists in `utils/actors.py` name supplier mutations (`recordScore`, `resolveQcRequest`, ...). WME defines its own operator/editor/approver roles and its own allowlists.
- **Credentials.** The reference engine stores no provider credentials and has no MarketingConnection analog; nothing to copy. WME stores references only (plan §4: "Store secret references rather than secrets"), and `MarketingConnection` readiness is evidence-based.
- **Supplier receipt/outreach/human-action semantics.** SH-02's `receipt`, `outreach`, `score_revision` entities encode supplier mail/grade flows. The guard set carries over; the entities and their write paths (for example, `recordSendOutcome`, transport ownership) do not.
- **Outbox.** Absent from the reference (grep verified above); designed fresh in S2-3.
- **Policy-installation tolerance.** `utils/rls.py` lines 102–103 log a warning and continue on RLS failure; the new engine fails hard (S1-1).
- **Test harness assumptions.** The reference suite initializes against environment-provided PostgreSQL (`tests/conftest.py`, `pg_integration_test.py`; both read env vars `PG_HOST`, `PG_PASSWORD`, ...), and `pyproject.toml` declares no pytest-postgresql. The WME plan requires hermetic PostgreSQL integration tests under a constrained runtime role, so the new engine needs pytest-postgresql (or an equivalent isolated-Postgres fixture) as a new test dependency, with the reference's fixture-based live-PG scripts reserved for cross-service evidence only.
- **Completed-status claims.** The plan §1 explicitly bars inheriting completed-status claims from the reference; nothing in this artifact asserts supplier work as done.

## 6. Open decisions and gates

Exact references from the plans; every item needs a named owner before the slice that depends on it.

1. **Gateway integration facts.** "Confirm exact gateway initialization, dispatch return type, GraphQL error handling, secret resolution, and principal fields before implementing the manifest." (plan §3). Gate for S0-1.
2. **Owners before implementation.** "Before implementation, assign owners for gateway identity, PostgreSQL/runtime role, public-session binding, Marketing local intake, ad provider certification, model/privacy terms, CI authorization and social accounts." (plan §10). Phase 0 exit precondition for E-00.
3. **Contract acceptance.** E-00 is done only when "Owners accept tenant and service contracts; unresolved gates visible" (plan §8).
4. **Marketing Engine local-only intake.** Plan §6 lists the four required owner-provided capabilities (source/policy-aware local-only intake and replay exclusion; unique tenant-scoped idempotency key with conflict and atomic commit; durable retention and restricted inbox/export; verified service permissions and tenant/site mapping). Plan §6 also forbids the shortcut: "Do not enable intake against the unsafe legacy operation by adding an unverified `local_only` flag to a request." Gate for S3-2 and E-03 exit.
5. **Ad provider findings are Marketing Engine gates.** "Ad readiness must be provider/account-specific. Prior review identified provider-only credential caching (C28), incomplete live OpenAI Ads certification and no Google Ads adapter. Treat these as Marketing Engine gates to reverify, not changes delivered in this repository." (plan §8). Out of engine scope; recorded for the kick-off register.
6. **Retention and consent decisions.** Lead retention proposed at 90 days as "a pilot default; confirm it matches the tenant's sales cycle and legal basis" (architecture §8); §21.5 requires per-locale AI disclosure and consent wording "reviewed by the tenant data owner", answer-quality thresholds, and model-provider data terms "before any visitor PII reaches a model". Gate for S2-1's `AssistantConfigVersion` and S3-2 retention policy.
7. **Runtime role and migration credential.** Architecture §14 requires the production runtime role to be neither table owner, superuser, nor `BYPASSRLS`, with migrations on a separate credential; plan §10 names its owner assignment as a pre-implementation item. Gate for S1-1 acceptance.
8. **Model provider selection.** "a provider whose terms exclude training on inputs and limit retention, in an approved processing region" must be settled in Phase 0 (architecture §8). Recorded in `AssistantConfigVersion`, selected by Marketing-free engine data; no engine code depends on the choice.

## 7. Proposed implementation order with verification

Commands are the checks each slice must make exist and pass. No code existed at the time, so every path below is the named future target in the planning-only tree. Sequencing follows dependency, not package ID.

| Step | Delivers | Verification |
|---|---|---|
| 1 | S0-1 gateway proof | `pytest website_management_engine/tests/test_gateway_dispatch.py` |
| 2 | S0-2 schema snapshot and fixtures | `python scripts/export_graphql_schema.py` then `pytest website_management_engine/tests/test_schema_snapshot.py` |
| 3 | S0-3 role/action matrix | `pytest website_management_engine/tests/test_actors.py website_management_engine/tests/test_rbac.py` |
| 4 | S1-1 migration chain, prefix `wme_` | `alembic upgrade head && alembic downgrade -1 && alembic upgrade head` in `migration/` |
| 5 | S1-1 RLS two-tenant isolation under runtime role | `pytest website_management_engine/tests/test_rls_isolation.py` (pytest-postgresql fixture, connection-reuse and missing-context fail-closed cases; plan E-TEN-01) |
| 6 | S2-3 outbox and evidence foundation | `pytest website_management_engine/tests/test_outbox_atomic.py test_state_transitions.py test_operation_attempts.py` (concurrent same-key writers, fence rejection) |
| 7 | S2-1 tenancy and configuration records | `pytest website_management_engine/tests/test_tenant_records.py test_assistant_config.py` (composite FK denial, immutable config version) |
| 8 | S2-2 session and handoff records | `pytest website_management_engine/tests/test_session_guard.py test_lead_handoff.py` (E-LEAD-01 semantics: same-key concurrency, payload-change conflict, no PII columns) |
| 9 | S3-1 readiness projection and health | `pytest website_management_engine/tests/test_readiness_projection.py` (blocked without recorded evidence) |
| 10 | S3-2 expiry, retention, reconciliation | `pytest website_management_engine/tests/test_handoff_reconciliation.py` (timeout, crash, restore paths; E-LEAD-02, E-PII-01 against fixture receipts) |
| 11 | S2-3 crash/restore persistence | restart drill: kill between handoff commit and outbox dispatch, verify resumable intent — `pytest -k restore` suite in `tests/restore/` |
| 12 | E-03 exit | full pilot-operations pass plus Marketing Engine owner's recorded local-only observation evidence; store sanitized results per architecture §18 ("Store results under `docs/test_results/<phase>/<run-id>/`") |

Steps 1–8 are executable without any external owner decision beyond the role/migration credentials. Step 10's and step 12's exit status depends on gate 4 (Marketing local-only certification); steps 5, 7, 8 also depend on gate 7 (runtime role). Steps 5–12 run every database test through the constrained role, never the owner role.

## 8. Known limits of this analysis

- The plan's proposed source tree has no files yet; every path in this artifact is a target name, verified only against the plan §3 layout and the reference structure.
- Marketing Engine claims (unsafe legacy intake, C28, missing Google adapter) are repeated review findings from the plans, treated here as gates to verify, not as statements about that project's current code. This analysis did not open `silvaengine/marketing_engine/`.
- The companion agent-system and workbench plans were read only where cross-service contracts matter (lead handoff ownership, inbox authorization, enablement gating); their internal scope is owned by their own kickoff analyses.
