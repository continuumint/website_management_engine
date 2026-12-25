# AGENTS.md: `website_management_engine`

Rules for people and coding agents changing this project. [CODING_STANDARDS.md](CODING_STANDARDS.md) is the shared baseline; this file adds what is specific to the Website Engine.

| Read | For |
|---|---|
| [Development plan](docs/DEVELOPMENT_PLAN.md) | Ownership, data model, operations, status and tests |
| [Operations runbook](docs/OPERATIONS_RUNBOOK.md) | Migrations, uncertain writes, scheduled jobs, backup and restore |
| [Marketing certification](docs/MARKETING_CERTIFICATION.md) | The checks that must pass before live lead intake |
| [Platform plan](../website_management_platform/docs/DEVELOPMENT_PLAN.md) | Cross-project status, blockers and launch gates |

## What this project does

The Engine is the system of record for websites. It stores site configuration, visitor sessions, lead handoffs, content versions, human decisions, releases, measurements and social posts. It publishes one GraphQL route through the gateway and supports PostgreSQL only.

**The Agent proposes, people decide, and the Engine records and guards.** It makes no calls to models or providers. It never stores a visitor's email, phone number or conversation; Marketing owns contact details.

It runs locally. It is not approved for public use.

## Set up and test

Use Python 3.12 or later. Some dependencies are private SilvaEngine packages, so install those first from the list in the [gateway's requirements](../docker-website-management-gateway/requirements-silvaengine.txt). Then, from this folder:

```sh
pip install -e ".[postgresql,dev]"
python -m pytest website_management_engine/tests -q
```

| Suite | How to run | What it proves |
|---|---|---|
| Offline | Leave `TEST_DATABASE_URL` unset | Rules, permissions and the schema snapshot. PostgreSQL tests skip. |
| PostgreSQL | Set `TEST_DATABASE_URL` | Also row security with a restricted role, concurrent writes and migrations |

Run both before merging. **An offline pass says nothing about tenant isolation.**

> **Use a disposable database.** The PostgreSQL tests roll migrations back to `0005`, which drops the improvement and social tables. The [runbook](docs/OPERATIONS_RUNBOOK.md#1-set-up-a-database) shows how to start a throwaway one.

## Layout

```text
website_management_engine/
  schema_snapshot.graphql        published schema (v0.8), checked by a test
  docs/
  migration/alembic/versions/    0001 to 0007
  scripts/
    export_graphql_schema.py     regenerates the schema snapshot
    certify_marketing_intake.py  checks a Marketing candidate (C1 to C5)
    seed_demo.py                 fills one tenant with demo records
  website_management_engine/
    main.py  schema.py           module entry points and GraphQL root
    dev_server.py                local server
    handlers/config.py           settings and the database session
    models/postgresql/           one table per file
    models/repositories/         all data access; get_repo() is in dispatch.py
    queries/ mutations/ types/   GraphQL operations
    rules/                       the three scheduled jobs
    utils/                       actors, crypto, errors, lifecycle, rls
    tests/
```

## Rules you must not break

1. **Keep tenants apart.** Every query is scoped by the partition key, `endpoint_id#Part-Id`. Every tenant table has row security enabled and forced.
2. **Run as a restricted role.** The runtime role must not be a superuser or table owner, or have `BYPASSRLS`; any of these can defeat row security. The default local stack does not meet this yet.
3. **Store no contact details.** This covers tables, events, logs, metrics and test data (E-PII-01).
4. **Take identity only from the gateway's verified context.** Never accept an approver, role or tenant from the request.
5. **Only people decide.** Agents and schedulers are refused by every operation in `HUMAN_DECISION_MUTATIONS`, whatever role they claim.
6. **Bind each decision to an exact subject hash and revision.** If either has changed, return `STALE_SUBJECT`.
7. **One submission key means one handoff.** The key is unique for each tenant and Marketing connection. Changed data under the same key is a conflict.
8. **A timeout is not a failure.** Park an uncertain write as `PendingReconciliation` and keep its original key. An expired lease proves nothing about the outcome.
9. **Fence deployments and social posts.** The begin operation returns the token; the Engine stores only its hash. Every later step must present it.
10. **Never change an approved configuration or content version.** Create a new one.
11. **Fail when row security cannot be installed.** Do not log a warning and continue.
12. **Keep scheduled jobs paused** until the tenant's owner approves retention and recovery.

`WMS_CONTENT_DRAFT_ACTOR` controls who may write drafts. Unset means `agent-or-human`. An unrecognized value means `person-only`, so a typing mistake can remove agent access but never grant it.

## Known defects

Fix these before live intake. Do not describe recovery as complete.

- The receipt sweep reads only `PendingReconciliation`, so it misses handoffs stuck in `Submitting`.
- The sweep calls the receipt lookup twice for each handoff it resolves.

Both are in [receipt_reconciliation.py](website_management_engine/rules/receipt_reconciliation.py).

## When you change something

| Change | Also do |
|---|---|
| An operation or type | Run `python scripts/export_graphql_schema.py`. Update [section 8.1](docs/DEVELOPMENT_PLAN.md#81-operations) of the plan, the Workbench's schema copy and documents, and the Agent's pinned schema. |
| A new mutation | Add it to `ALL_MUTATIONS` and to the allowlists in `utils/actors.py`. Test an allowed and a refused caller. |
| A new table | Add a migration, the table's row security and its entry in `utils/rls.py`. Test it with two tenants. |
| An error | Use a code from `utils/errors.py`. A new code changes the contract with the Agent and Workbench. |
| A domain change | Write the record, audit row and outbox event in one transaction |

- Use `get_repo()` in queries and mutations. Do not import a table model there.
- Do not apply a migration to a shared database without its owner's approval.
- Stage files by name; never use `git add -A`.
