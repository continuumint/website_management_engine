# Website Engine operations runbook

**Version:** 1.1 · **Updated:** 2026-12-25

Use this runbook to set up a database, recover uncertain work, respond to an outage and restore from a backup. The [development plan](DEVELOPMENT_PLAN.md) explains the design. To run the full local stack, start with the [gateway README](../../docker-website-management-gateway/README.md).

| Situation | Go to |
|---|---|
| I need a database for development or tests | [1. Set up a database](#1-set-up-a-database) |
| I don't know whether a write succeeded | [2. Resolve an uncertain write](#2-resolve-an-uncertain-write) |
| A provider account must be cut off | [3. Revoke access](#3-revoke-access) |
| Marketing or the model is down | [4. Handle an outage](#4-handle-an-outage) |
| How long is data kept? | [5. Retention](#5-retention) |
| I need to back up, restore or remove a tenant | [6. Backup, restore and offboarding](#6-backup-restore-and-offboarding) |

**Owner action** marks a step that the Engine cannot do and that needs a named person.

> The commands were first run on 2026-12-11. The restore command in section 6 has since been corrected and has not been run again. Rehearse it before you rely on it.

## 1. Set up a database

These steps create a standalone database for development or tests. The Compose stack creates its own and migrates it with `engine-migrate`. Stop that stack first, or change the port below, because both use port 5432.

### Start PostgreSQL

```sh
docker run -d --name wme-pg \
  -e POSTGRES_USER=wme -e POSTGRES_PASSWORD=wme-local -e POSTGRES_DB=wme \
  -p 127.0.0.1:5432:5432 postgres:16
docker exec wme-pg pg_isready -U wme
```

`docker stop` and `docker start` keep the data. If you remove the container, create it again and repeat the migrations.

### Create the tables

From `website_management_engine/migration/`:

```sh
DATABASE_URL="postgresql+psycopg2://wme:wme-local@localhost:5432/wme" alembic upgrade head
```

This runs migrations `0001` to `0007` and turns on row security. It stops if a security policy cannot be installed.

> `alembic downgrade -1` **drops the social tables and their data.** Use it only to rehearse a rollback on a disposable database.

### Run the tests

From `website_management_engine/`:

```sh
# Offline: PostgreSQL tests are skipped
python -m pytest website_management_engine/tests -q

# With PostgreSQL: use a disposable database
TEST_DATABASE_URL="postgresql+psycopg2://wme:wme-local@localhost:5432/wme" \
  python -m pytest website_management_engine/tests -q
```

In PowerShell, set the variable first with `$env:TEST_DATABASE_URL = "…"`.

The second command rolls migrations back and forward, so it deletes improvement and social records. Only this run tests row security and concurrent writes.

### Use a restricted role for the service

The `wme` user above is a superuser. Superusers bypass row security, so use it only for migrations.

**Owner action:** create a separate runtime role that:

- is not a superuser and has no `BYPASSRLS`
- owns none of the tables
- can select, insert, update and delete, but cannot change the schema

The tests create such a role, `wme_runtime`; see [test_postgres_certification.py](../website_management_engine/tests/test_postgres_certification.py). The default Compose stack does not use one yet.

## 2. Resolve an uncertain write

Use this when a deployment or social post may or may not have gone through.

**Do not start it again.** The provider may already have acted. A timeout or an expired lease does not prove that it failed.

### How claims work

- `beginDeployRun` and `beginSocialPublication` claim the work and return a fence token. There is one claim per deployment run, and one per post version and destination.
- The Engine stores only a hash of the token. Every later step must present the token, and the wrong one returns `FORBIDDEN`.
- Repeating the begin call with the same arguments returns the existing claim. It does not start a second one.
- `beginDeployRun` returns `STALE_SUBJECT` for the wrong manifest hash and `FORBIDDEN` if no person has approved the release.

### What to do

1. **Confirm the state.** An uncertain deployment is recorded as `unknown`, or as `pending_reconciliation` after its lease expires. An uncertain post is recorded as `unknown`.
2. **Find out what happened. Owner action:** check the provider's own account. The Engine does not contact providers.
3. **Record the finding.** For a post, use `reconcileSocialPublication`. If the provider shows nothing, the post stays pending: it may only be delayed.
4. **Keep the evidence.** Observations are added, never edited.

For lead handoffs, the same rule applies: look up the receipt by the original submission key and record the result with `reconcileLeadHandoff`.

The tests for this behavior are [test_release_integrity.py](../website_management_engine/tests/test_release_integrity.py) and [test_social.py](../website_management_engine/tests/test_social.py).

## 3. Revoke access

The Engine stores a *reference* to each credential, never the credential. It rejects values that look like secrets.

| Task | Where |
|---|---|
| Rotate a credential | **Owner action:** change it in the deployment's secret store. The Engine's reference stays the same. |
| Revoke a provider's access | **Owner action:** revoke it at the provider |
| Confirm the effect | Read `siteReadiness` |

Readiness comes from recorded evidence, not from a stored flag. Without an active Marketing connection, it reports the connection as `missing` or `blocked`. Without an analytics connection, the measurement requirement stays open.

Changing a credential at the provider does not update the Engine's records by itself. Check that the recorded connection state matches.

## 4. Handle an outage

1. **Read `siteReadiness`.** It names what is open:

   | Requirement | Meaning |
   |---|---|
   | `assistant-config-not-active` | No active assistant configuration |
   | `marketing-connection-missing` | No Marketing connection is recorded |
   | `marketing-connection-blocked` | A connection exists but is not usable |
   | `marketing-intake-certification` | Evidence or a contract version is missing |

2. **Leave uncertain handoffs pending.** Nothing fails or retries on its own.
3. **Look for handoffs stuck in `Submitting`.** Read `leadHandoffList` with `recoveryState: "Submitting"`. The sweep does not find these yet.
4. **Do not record zeros.** An unavailable analytics or search source is missing data, not no traffic.
5. **Before resuming, owner action:** confirm that Marketing passes [certification](MARKETING_CERTIFICATION.md) and provides a receipt lookup.

### Scheduled jobs

The Engine defines three jobs. **All are paused, and this project contains no scheduler.** To enable one, change its registry entry through code review, then have the deployment's scheduler call it once per tenant.

| Job | Suggested schedule | What it does |
|---|---|---|
| `session-expiry` | Every 5 minutes | Expires visitor sessions past their limit |
| `handoff-retention` | Daily at 03:00 | Flags handoffs past their retention period |
| `receipt-reconciliation` | Every 10 minutes | Looks up receipts for `PendingReconciliation` handoffs |

`receipt-reconciliation` needs a receipt lookup supplied by the caller. Without one, it reports what it reviewed and changes nothing.

> **Do not enable `receipt-reconciliation` yet.** It misses handoffs stuck in `Submitting`, and it looks up each resolved handoff twice.

## 5. Retention

| Record | Default | Status |
|---|---|---|
| Handoff, received or cancelled | 90 days | Proposed; the tenant must approve it |
| Handoff, failed | 180 days | Proposed; the tenant must approve it |
| Visitor session | Set by the approved assistant configuration | Expired by `session-expiry` or `expireAssistantSession` |
| Approvals and deployment observations | Kept | Added to, never edited |

`handoff-retention` does not delete anything. It writes one event for each handoff past its period, with identifiers and a fingerprint but no contact details. Repeated runs do not create duplicates.

Marketing deletes contact details, on its own schedule. An event in the Engine does not prove that it has.

## 6. Backup, restore and offboarding

### Back up

```sh
docker exec wme-pg pg_dump -U wme -d wme > wme-backup-$(date +%F).sql
```

The file contains tenant records, so store it securely. It does not contain database roles; recreate the runtime role separately.

**Owner action:** Marketing backs up its own data. No backup schedule has been set or rehearsed for either system.

### Restore

Restore to a new container on another port, so that the original stays untouched:

```sh
docker run -d --name wme-pg-restore \
  -e POSTGRES_USER=wme -e POSTGRES_PASSWORD=wme-local -e POSTGRES_DB=wme \
  -p 127.0.0.1:5433:5432 postgres:16
docker exec wme-pg-restore pg_isready -U wme
cat wme-backup-YYYY-MM-DD.sql | docker exec -i wme-pg-restore psql -v ON_ERROR_STOP=1 -U wme -d wme
```

If the backup grants access to a runtime role, create that role before you load it.

Check that row security survived:

```sh
docker exec wme-pg-restore psql -U wme -d wme -tAc \
  "SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity"
```

The answer must be `42` at migration `0007`. **If it is lower, do not connect the service to this database.**

Then:

1. Connect with the restricted runtime role and confirm that one tenant cannot read another's records.
2. Reconcile unresolved handoffs by their original submission keys. Never create new keys. **Owner action:** this needs Marketing's certified receipt lookup.
3. Record how long recovery took and how much data was lost, and compare both with the agreed targets.

### Remove a tenant

No operation deletes a tenant. **Owner action:** plan each removal with the tenant's owner. It needs revoked access (section 3), an agreed retention outcome (section 5) and an export of the audit records that must be kept. The export tooling does not exist, and the process has not been rehearsed.

## What this runbook does not cover

These parts are not delivered: live Marketing intake, a real model provider, live social providers, and an approved deployment with a restricted database role.
