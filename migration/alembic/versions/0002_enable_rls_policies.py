"""Enable and force Row-Level Security on every tenant table (S1-1).

Policy per tenant partition: partition_key must equal
`current_setting('app.tenant_id', true)`. Both USING and WITH CHECK are
installed so writes outside the partition are rejected, not just reads.

Isolation boundary requirements (architecture §14; plan §5):
- The runtime role must be neither table owner, superuser, nor hold
  BYPASSRLS. FORCE ROW LEVEL SECURITY covers the owner, but a
  BYPASSRLS role silently sees everything — the deployment MUST NOT
  grant it. Migrations run on a separate credential.
- `app.tenant_id` is set per transaction with SET LOCAL
  (utils/rls.py); a pooled connection reused for another tenant cannot
  inherit scope because SET LOCAL dies with the transaction.

This revision FAILS on any non-PostgreSQL dialect rather than silently
skipping isolation (S1-1 correction over the reference engine).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10
"""
import sys
from pathlib import Path

import sqlalchemy as sa
from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from website_management_engine.models.postgresql.base import (  # noqa: E402
    prefixed_table,
)
from website_management_engine.utils.rls import (  # noqa: E402
    POLICY_NAME,
    _RLS_TABLES,
)

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "RLS enablement requires PostgreSQL; refusing to run the "
            "isolation migration on a different backend."
        )
    for table_name in _RLS_TABLES:
        full_name = prefixed_table(table_name)
        op.execute(f"ALTER TABLE {full_name} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {full_name} FORCE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        op.execute(
            f"CREATE POLICY {POLICY_NAME} ON {full_name} "
            f"USING (partition_key = current_setting('app.tenant_id', true)) "
            f"WITH CHECK (partition_key = current_setting('app.tenant_id', true))"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "RLS removal requires PostgreSQL; refusing to run on a "
            "different backend."
        )
    for table_name in _RLS_TABLES:
        full_name = prefixed_table(table_name)
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        op.execute(f"ALTER TABLE {full_name} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {full_name} DISABLE ROW LEVEL SECURITY")
