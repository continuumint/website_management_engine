# Website Management Engine — Operations Runbook

**Version:** 1.0 · **Date:** December 11, 2026
**Basis:** `DEVELOPMENT_PLAN.md` v1.0 (§5, §6, §7, §10), plan §8.1 delivered-state annotations.
Every step names the concrete command and the code surface (mutation/query names) it exercises, or says explicitly that a live-owner action is required. Commands verified 2026-12-11 on the local `wme-pg` container; output tails are pasted as run.

## 1. Standing up the environment

1. **Database container** (plan §3 style: PostgreSQL only, no silent backend fallback):

   ```sh
   docker run -d --name wme-pg \
     -e POSTGRES_USER=wme -e POSTGRES_PASSWORD=wme-local -e POSTGRES_DB=wme \
     -p 5432:5432 postgres:16
   docker exec wme-pg pg_isready -U wme   # -> accepting connections
   ```

2. **Schema and RLS install** — one command, full chain 0001–0007 (lead pilot, RLS, content, release, locale/measurement, improvement/operations, social):

   ```sh
   cd website_management_engine/migration
   DATABASE_URL="postgresql+psycopg2://wme:wme-local@localhost:5432/wme" alembic upgrade head
   ```

   Rollback drill (plan §9 keeps migration evidence separate): `alembic downgrade -1 && alembic upgrade head`. Migration 0002's RLS install path fails hard when an expected policy is absent (`utils/rls.py:create_rls_policies` — no warn-and-continue).

3. **Test suites, both modes** (from the repo root):

   ```sh
   TEST_DATABASE_URL="postgresql+psycopg2://wme:wme-local@localhost:5432/wme" \
     python -m pytest website_management_engine/website_management_engine/tests -q
   # -> 168 passed, 15 warnings in 7.40s
   python -m pytest website_management_engine/website_management_engine/tests -q
   # -> 124 passed, 44 skipped, 2 warnings in 3.70s
   ```

   Unit mode skips PostgreSQL-certified cases and labels them accordingly; RLS and concurrent-write claims are only certified by the `TEST_DATABASE_URL` run (plan §9).

4. **Non-superuser runtime role.** The `wme` user is a migration/admin credential; a superuser bypasses RLS and must never issue runtime queries. `tests/test_postgres_certification.py` (line 90) creates the runtime role the engine model assumes: `wme_runtime`, `NOSUPERUSER NOBYPASSRLS`, not any table owner. All runtime SQL runs through `utils/rls.set_rls_context` (transaction-local `app.tenant_id`) under an equivalent non-superuser principal. Deployment action: provision the production runtime role with these properties; owner assignment is a plan §10 item.

5. **Stop / restart** — `docker stop wme-pg` and `docker start wme-pg`; the container's data volume survives both by default. A removed container (`docker rm` then the `docker run` above) starts empty and needs step 2 again. The in-suite restart drill runs stop-start semantics against a fresh session (`tests/test_pilot_operations.py::test_committed_job_state_reads_back_from_fresh_session`); a live container restart/restore with Marketing-local evidence is the open E-03 exit gate.

## 2. Unknown-write reconciliation (E-06 / E-09)

**Fenced semantics.** One deploy claim per deploy run, one publication claim per (version, destination); a fence token gates every renewal, completion, and observation append.

- Where tokens are issued: the begin mutations return the token once in their response — `beginDeployRun` (`mutations/release.py`: `data["fence_token"]`) and `beginSocialPublication` (`mutations/social.py`, same). `beginDeployRun` refuses a wrong manifest hash with `STALE_SUBJECT` and a missing recorded human approval with `FORBIDDEN` (approvals go through `recordContentDecision`, which binds the exact subject hash — no new approval path at the release layer).
- How tokens are validated: the engine stores only a hash — `models/repositories/deploy_run_repo.py:fence_token_hash` and `models/repositories/social_publication_repo.py:fence_token_hash`. Every fenced mutation (`renewDeployLease`, `completeDeployRun`, `appendProviderDeployment`, `recordSocialPublicationObservation`, `reconcileSocialPublication`) passes the presented token into `check_fence`, which raises `FORBIDDEN` on hash mismatch: a stale worker is not the fenced owner. Replaying the begin call with identical arguments returns the existing claim and token; nothing mints a second concurrent claim.
- Reconciling an unknown outcome (E-OPS-01 procedure):
  1. **Observe unknown.** `completeDeployRun` records `unknown`, `renewDeployLease` on an expired lease parks the run in `pending_reconciliation`; `recordSocialPublicationObservation` records outcome `unknown`. Lease expiry alone never proves a write failed (plan §7); the run/publication simply parks.
  2. **No blind retry.** Do not re-run the begin mutation as if the claim were new — the existing claim replays, never re-executes, and the external write may already exist. An email or other loose identifier is not a dedupe identity; only the stored claim key and fence token are.
  3. **Reconcile findings.** `reconcileSocialPublication` (`mutations/social.py`) applies a verified finding to the parked publication. `not-found` cannot prove absence: the publication stays pending (the provider may be slow, not failed). Append-only observations are never edited.
  4. **Live-owner action required** for the actual external verdict: the provider read that yields a verified finding happens at the owning provider account, not in this engine. Until live LinkedIn/X/Bluesky execution exists, this step stays a human/authorized-client action; the engine records it and never invents it.
- Proof surfaces: `tests/test_release_integrity.py`, `tests/test_social.py` (stale-fence and unknown-outcome cases; E-OPS-01).

## 3. Account/provider revocation

- **Credential handling.** Connection mutations (`linkSocialAccount`, `createAnalyticsConnection` in `mutations/measurement.py`, and the E-07 mappings) store a credential *reference* only and refuse secret-shaped values (`models/repositories/analytics_connection_repo.py:require_credential_reference`). The secret material lives in the gateway secret resolver, outside this repository.
- **Rotation** is a live-owner action: change the material in the gateway secret store; the engine record's opaque reference does not change. Revocation of provider access likewise happens at the provider. Do not put material in `credential_ref` — the mutation path rejects it.
- **Record-level isolation after revocation.** Every connection row is tenant-partitioned; RLS is enabled and forced on all 42 tenant tables (`pg_class.relrowsecurity AND relforcerowsecurity` = 42 on the certified container), and `set_rls_context` scopes every transaction, so a deactivated connection's writes cannot leak into another partition.
- **Operator surface after revocation.** `siteReadiness` (`queries/site_readiness.py`) derives connection states from recorded rows only: no active Marketing connection row ⇒ `missing`/`blocked` and the corresponding named gates open; no recorded analytics connection keeps the measurement gate open. Readiness is evidence-derived, nothing is a stored flag, and nothing defaults to green — a revoked connection turns the gates on by itself.

## 4. Unavailable Marketing / model service

- **Readiness projection is the first check.** `siteReadiness(siteId)` (`queries/site_readiness.py`, resolver `resolve_site_readiness`) surfaces every open gate from recorded evidence: `assistant-config-not-active`, `marketing-connection-missing`, `marketing-connection-blocked`, `marketing-intake-certification` (the S0-4 register in code form; certification requires recorded `readiness_evidence` plus a non-empty `contract_version`).
- **Jobs stay paused.** `rules/__init__.py:JOB_REGISTRY` registers `session-expiry`, `handoff-retention`, `receipt-reconciliation` all with `enabled=False`; `enabled_jobs()` is empty by default and no default code path runs a job. Enabling one is an explicit coded, reviewed deployment decision. There is no scheduler in this repo — invocation is by the deployment's scheduler calling the registered callable per tenant partition.
- **Behavior during the outage.** Pending handoffs hold `PendingReconciliation` (`mutations/lead_handoff.py:reconcileLeadHandoff` records the honest state; plan §7 state machine). Reconciliation without a certified lookup is an honest no-op that reports what it reviewed and changes nothing (`rules/receipt_reconciliation.py` — the Marketing certified receipt lookup, injected by the caller, is the E-03 exit gate). Nothing auto-fails and nothing retries blindly. GEO/analytics unavailability never produces a zero-citation or zero-evidence metric (E-ANA-01).
- **Live-owner action required** to resume: certify the local-only intake per the S0-4 register and only then inject the certified receipt lookup and un-pause jobs explicitly.

## 5. Retention

- **Record-class defaults** (code, `rules/__init__.py`): `DEFAULT_RETENTION_DAYS = {"Received": 90, "Failed": 180, "Cancelled": 90}` for terminal `LeadHandoff` rows. Short-lived: the `session-expiry` job calls `rules/session_expiry.py:expire_due_sessions` to expire `AssistantSession` rows past `expires_at` per the pinned config policy; the operator-facing mutation is `expireAssistantSession` (`schema_snapshot.graphql:752`). Long-lived: approval evidence and deployment observations are immutable/append-only (`appendProviderDeployment`, `recordSocialPublicationObservation` — no edits, replay-protected).
- **Durations are marked tenant-pending.** Per architecture §8 the 90-day lead retention is a pilot default pending the tenant's approval; the defaults are configuration the job accepts via `durations`, never hard behavior. Approving durations with the tenant is a live-owner action before collection enables.
- **Mechanics.** The `handoff-retention` job (schedule `0 3 * * *`) flags terminal handoffs past their window in deduped outbox events carrying identifiers and the payload fingerprint only; idempotent forever by the `partition + operation + stable payload` dedupe. The engine stores no contact PII (E-PII-01); actual deletion of personal data happens at the owning service (Marketing Engine's restricted inbox/export — S0-4 register), while the engine's flags preserve minimal audit (plan §10).
- **No scheduled execution by default:** the jobs are PAUSED pilots; run explicitly per the §4 invocation note or in tests (`tests/test_pilot_operations.py`).

## 6. Offboarding and restore gates (plan §10)

1. **Independent backups.** Engine database:

   ```sh
   docker exec wme-pg pg_dump -U wme -d wme > wme-backup-$(date +%F).sql
   ```

   Marketing Engine is backed up independently by its owner; this runbook does not cover it (service boundary, plan §10). Backup scheduling and rehearsal cadence: **live-owner action pending** — no certified backup schedule has been rehearsed yet.
2. **Restore drill.**

   ```sh
   docker run -d --name wme-pg-restore \
     -e POSTGRES_USER=wme -e POSTGRES_PASSWORD=wme-local -e POSTGRES_DB=wme \
     -p 5432:5433 postgres:16
   cat wme-backup-YYYY-MM-DD.sql | docker exec -i wme-pg-restore psql -U wme -d wme
   # verify isolation surface survived the restore:
   docker exec wme-pg-restore psql -U wme -d wme -tAc \
     "SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity"
   # -> 42
   ```

   The policy count must equal the certified number; a lower count means the restore is not the isolation-certified surface — do not point runtime at it. Then `alembic downgrade -1 && alembic upgrade head` against it as the rollback drill.
3. **Receipt reconciliation after restore.** Re-run the `receipt-reconciliation` sweep — `rules/receipt_reconciliation.py:reconcile_pending_handoffs` (job `receipt-reconciliation`; operator-facing state reads go through `reconcileLeadHandoff` and the handoff health queries) — over the restored store with the original `submission_key`s; the sweep never re-mints keys — a restored `submission_key` is the dedupe identity. Mapped-tenant reconciliation against the live Marketing service after restore: **live-owner action pending the certified receipt lookup (E-03 exit gate).**
4. **Offboarding.** Decommission steps the engine code carries: none beyond revocation (§3) and retention flags (§5); a tenant is not deleted by any delivered mutation (`create_tenant` only creates and `models/postgresql/tenant.py` carries a status default) — removing a tenant with its minimal retained audit is a deliberate, owner-approved operation. Live-owner actions pending tooling and evidence: minimal-audit export, measured RPO/RTO (plan §10 requires measured values; only a durable-commit expectation exists today), and the offboarding rehearsal itself.

## Limits of this runbook

Live gateway deployment, the workbench gateway session, A2A runtime, a real model provider, live Marketing intake, and live social providers are not delivered; every section above marks the operator steps that depend on them as live-owner actions. Commands in §1, §2 evidence checks, §5 defaults, and the §6 restore/RLS verification were run as written on 2026-12-11.
