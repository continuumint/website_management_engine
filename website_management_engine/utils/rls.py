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

The runtime role must be neither the table owner, superuser, nor hold
``BYPASSRLS`` (architecture §14; the migration comments carry the
requirement). RLS cannot be certified without PostgreSQL (plan §9);
SQLite tests label themselves accordingly.
"""
from __future__ import print_function

__author__ = "bibow"

import logging
from typing import Any

from sqlalchemy import text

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

POLICY_NAME = "tenant_isolation"


def set_rls_context(session: Any, partition_key: str) -> None:
    """Set the RLS tenant context for the current transaction (fail closed).

    Uses ``SET LOCAL``: the context dies with the transaction, so a
    pooled connection reused for tenant B cannot inherit tenant A's
    scope. Only meaningful on PostgreSQL; other backends (test-only
    SQLite) skip the statement because no policy exists there.
    """
    if not partition_key:
        raise ValueError("partition_key must be non-empty for RLS context.")
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        logger.debug(
            "RLS context skipped on non-PostgreSQL dialect %s (test-only; "
            "RLS certification requires PostgreSQL, plan §9)",
            bind.dialect.name,
        )
        return
    session.execute(
        text("SET LOCAL app.tenant_id = :tenant"),
        {"tenant": partition_key},
    )


def create_rls_policies(engine: Any) -> None:
    """Enable + FORCE RLS and install the tenant policy on every table.

    Idempotent (drops the policy first) and **fail hard**: any error is
    raised so migration/init aborts instead of running without tenant
    isolation (S1-1 correction over the reference's log-and-continue).
    Policy name matches the reference convention.
    """
    from ..models.postgresql.base import prefixed_table

    with engine.connect() as conn:
        for table_name in _RLS_TABLES:
            actual = prefixed_table(table_name)
            conn.execute(text(f"ALTER TABLE {actual} ENABLE ROW LEVEL SECURITY"))
            conn.execute(text(f"ALTER TABLE {actual} FORCE ROW LEVEL SECURITY"))
            conn.execute(
                text(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {actual}")
            )
            conn.execute(
                text(
                    f"CREATE POLICY {POLICY_NAME} ON {actual} "
                    f"USING (partition_key = current_setting('app.tenant_id', true)) "
                    f"WITH CHECK (partition_key = current_setting('app.tenant_id', true))"
                )
            )
            logger.debug("RLS policy applied to %s", actual)
        conn.commit()


def verify_rls_policies(engine: Any) -> None:
    """Fail-closed audit: every _RLS_TABLES table must have an enabled,
    forced policy on the live database (S1-1 acceptance)."""
    from ..models.postgresql.base import prefixed_table

    with engine.connect() as conn:
        for table_name in _RLS_TABLES:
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
    "POLICY_NAME",
    "set_rls_context",
    "create_rls_policies",
    "verify_rls_policies",
]
