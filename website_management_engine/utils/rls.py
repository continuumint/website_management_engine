# -*- coding: utf-8 -*-
"""Row-Level Security helpers (S1-1).

Corrections over the reference engine (architecture §14, §20.1):

1. ``create_rls_policies`` **fails hard** when a policy cannot be
   installed — a missing tenant policy must never start runtime.
2. ``set_rls_context`` prefers transaction-local ``SET LOCAL`` so the
   tenant context cannot survive past the transaction boundary; every
   entry point re-sets the context before its first query. A
   connection-level escape exists, but its use requires resetting the
   context at every transaction boundary (tested by E-TEN-01).
   A session-level ``after_begin`` listener re-asserts the partition
   context on every transaction a session opens, so a frozen
   mutation's mid-flow ``commit`` (which starts a fresh transaction
   for the next statement) stays inside the same RLS scope without
   re-registering anything (S1-1 correction, architecture §5).

The runtime role must be neither the table owner, superuser, nor hold
``BYPASSRLS`` (architecture §14; the migration comments carry the
requirement). RLS cannot be certified without PostgreSQL (plan §9);
SQLite tests label themselves accordingly.
"""
from __future__ import print_function

__author__ = "bibow"

import logging
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# All ten phase 0–1 tables are tenant-partitioned by construction.
_RLS_TABLES = (
    "tenants",
    "sites",
    "assistant_config_versions",
    "assistant_sessions",
    "marketing_connections",
    "lead_handoffs",
    "state_transitions",
    "operation_attempts",
    "outbox_events",
    "monitoring_events",
)

# E-05 phase-3 tables (content governance + human review). Kept as a
# separate tuple: migration 0002 imports _RLS_TABLES and ran before
# these tables existed, so the runtime audit must cover both sets.
_CONTENT_RLS_TABLES = (
    "content_collections",
    "content_documents",
    "locale_contents",
    "content_versions",
    "media_assets",
    "teasers",
    "import_batches",
    "decision_requests",
    "approval_decisions",
    "human_actions",
)

# E-06 release integrity tables (migration 0004). Separate tuple as in
# 0003: migrations 0002/0003 ran before these tables existed, and the
# runtime audit covers all three sets.
_RELEASE_RLS_TABLES = (
    "deployment_targets",
    "release_manifests",
    "release_items",
    "check_runs",
    "deploy_runs",
    "provider_deployments",
    "webhook_receipts",
)

# E-07 locales/measurement tables (migration 0005). Same pattern:
# migrations 0002-0004 ran before these tables existed; the runtime
# audit covers all four sets.
_MEASUREMENT_RLS_TABLES = (
    "translation_policy_versions",
    "artifacts",
    "analytics_connections",
    "metrics_snapshots",
)
_IMPROVEMENT_RLS_TABLES = (
    "geo_observations",
    "content_insights",
    "insight_evidence",
    "enhancement_proposals",
    "github_repositories",
    "domain_assignments",
)
# E-09 social tables (migration 0007). Same pattern: migrations
# 0002-0006 ran before these tables existed; the runtime audit covers
# all previous sets.
_SOCIAL_RLS_TABLES = (
    "social_account_connections",
    "social_post_drafts",
    "social_post_versions",
    "social_publications",
    "social_publication_observations",
)

POLICY_NAME = "tenant_isolation"

# ``Session.info`` key naming the partition the session's transactions
# run under; set by ``set_rls_context``, read by the ``after_begin`` hook.
_PARTITION_KEY_INFO = "wme_rls_partition_key"


def _set_tenant_setting(partition_key: str) -> Any:
    # SET takes no bound parameter, and SQLAlchemy 2.1 with the psycopg 3
    # driver binds every parameter server-side, so the value goes through
    # set_config instead. The third argument keeps the setting transaction-local.
    return text("SELECT set_config('app.tenant_id', :tenant, true)").bindparams(
        tenant=partition_key
    )


def _on_transaction_begin(
    session: Any, transaction: Any, connection: Any
) -> None:
    """Re-assert the registered tenant context on each new transaction.

    Registered once on the base ``Session`` class, so every scoped or
    standalone session carries it. A registered partition triggers
    the transaction-local tenant setting on the transaction that just
    opened: the mid-flow ``commit`` calls inside the frozen mutations
    start a fresh transaction per remaining statement, and this hook
    keeps those statements inside the same RLS scope without
    re-registering anything (S1-1 correction, architecture §5). No
    partition registered (unauthenticated work or a fresh session)
    fails closed,
    and non-PostgreSQL dialects (test-only SQLite) are skipped.
    """
    partition_key = session.info.get(_PARTITION_KEY_INFO)
    if not partition_key or connection.dialect.name != "postgresql":
        return
    connection.execute(_set_tenant_setting(partition_key))


event.listen(Session, "after_begin", _on_transaction_begin)

def set_rls_context(session: Any, partition_key: str) -> None:
    """Set the RLS tenant context for the current transaction (fail closed).

    The setting is transaction-local, so the context dies with the
    transaction: a pooled connection reused for tenant B cannot inherit
    tenant A's scope. The partition is also registered on
    ``session.info``, so the ``after_begin`` listener re-asserts it at
    every later
    transaction boundary (mid-flow commits included). Only meaningful
    on PostgreSQL; other backends (test-only SQLite) skip the
    statement because no policy exists there.
    """
    if not partition_key:
        raise ValueError("partition_key must be non-empty for RLS context.")
    session.info[_PARTITION_KEY_INFO] = partition_key
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        logger.debug(
            "RLS context skipped on non-PostgreSQL dialect %s (test-only; "
            "RLS certification requires PostgreSQL, plan §9)",
            bind.dialect.name,
        )
        return
    session.execute(_set_tenant_setting(partition_key))


def all_rls_tables() -> tuple:
    """Every tenant table the runtime RLS audit must cover."""
    return (
        _RLS_TABLES
        + _CONTENT_RLS_TABLES
        + _RELEASE_RLS_TABLES
        + _IMPROVEMENT_RLS_TABLES
        + _SOCIAL_RLS_TABLES
    )


def apply_rls_tables(engine: Any, table_names: tuple) -> None:
    """Enable+FORCE RLS with the partition policy for exactly the named
    tables (the tenant_isolation policy). Idempotent and fail hard."""
    from ..models.postgresql.base import prefixed_table

    with engine.connect() as conn:
        for table_name in table_names:
            actual = prefixed_table(table_name)
            conn.execute(text(f"ALTER TABLE {actual} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {actual} FORCE ROW LEVEL SECURITY"))
            conn.execute(text(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {actual}"))
            conn.execute(
                text(
                    f"CREATE POLICY {POLICY_NAME} ON {actual} "
                    f"USING (partition_key = current_setting('app.tenant_id', true)) "
                    f"WITH CHECK (partition_key = current_setting('app.tenant_id', true))"
                )
            )
            logger.debug("RLS policy applied to %s", actual)
        conn.commit()


def create_rls_policies(engine: Any) -> None:
    """Enable + FORCE RLS and install the tenant policy on every table.

    Idempotent (drops the policy first) and **fail hard**: any error is
    raised so migration/init aborts instead of running without tenant
    isolation (S1-1 correction over the reference's log-and-continue).
    Policy name matches the reference convention.
    """
    from ..models.postgresql.base import prefixed_table

    apply_rls_tables(engine, all_rls_tables())


def verify_rls_policies(engine: Any) -> None:
    """Fail-closed audit: every _RLS_TABLES table must have an enabled,
    forced policy on the live database (S1-1 acceptance)."""
    from ..models.postgresql.base import prefixed_table

    with engine.connect() as conn:
        for table_name in all_rls_tables():
            actual = prefixed_table(table_name)
            row = conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = :name"
                ),
                {"name": actual},
            ).first()
            if row is None:
                raise RuntimeError(f"RLS audit: missing table {actual}")
            if not (row[0] and row[1]):
                raise RuntimeError(
                    f"RLS audit: {actual} is not ENABLEd and FORCEd"
                )
            policy = conn.execute(
                text(
                    "SELECT policyname FROM pg_policies "
                    "WHERE schemaname = current_schema() AND tablename = :name"
                ),
                {"name": actual},
            ).first()
            if policy is None:
                raise RuntimeError(
                    f"RLS audit: {actual} has no {POLICY_NAME} policy"
                )


__all__ = [
    "_RLS_TABLES",
    "_RELEASE_RLS_TABLES",
    "_MEASUREMENT_RLS_TABLES",
    "_SOCIAL_RLS_TABLES",
    "all_rls_tables",
    "POLICY_NAME",
    "_PARTITION_KEY_INFO",
    "_on_transaction_begin",
    "set_rls_context",
    "create_rls_policies",
    "verify_rls_policies",
]
