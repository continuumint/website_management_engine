"""Release integrity tables (E-06, phase 4).

Creates the seven E-06 entities as prefixed tables with composite
tenant-scoped foreign keys and enables+forces RLS with the shared
tenant_isolation policy on each (the same pattern as migration 0003;
0002/0003 behavior is untouched).

Integrity requirements carried by schema and policy (plan §4/§7):
- ReleaseManifest is frozen immutable and unique per content hash per
  tenant (freeze dedupes on the content hash).
- ReleaseItem binds subject + exact content hash + exact version; the
  freeze validation refuses an incomplete item set.
- DeployRun is one fenced claim per manifest; the fence token is
  stored only as its SHA-256, and an unknown outcome parks the run in
  pending_reconciliation instead of a failed verdict.
- ProviderDeployment and WebhookReceipt are append-only; the provider
  observation is unique per observation hash per tenant (replay
  protection).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10
"""
import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from website_management_engine.models.postgresql import (  # noqa: F401,E402
    CheckRunModel,
    DeployRunModel,
    DeploymentTargetModel,
    ProviderDeploymentModel,
    ReleaseItemModel,
    ReleaseManifestModel,
    WebhookReceiptModel,
)

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Foreign-key order matters: targets -> manifests -> items/checks ->
# runs -> observations/receipts.
_MODEL_ORDER = (
    DeploymentTargetModel,
    ReleaseManifestModel,
    ReleaseItemModel,
    CheckRunModel,
    DeployRunModel,
    ProviderDeploymentModel,
    WebhookReceiptModel,
)


def _require_postgresql(context: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            f"{context} requires PostgreSQL; refusing to run the "
            "phase-4 release integrity migration on a different backend."
        )


def upgrade() -> None:
    _require_postgresql("Release integrity tables")
    bind = op.get_bind()
    for model in _MODEL_ORDER:
        model.__table__.create(bind, checkfirst=True)
    from website_management_engine.utils.rls import POLICY_NAME

    for model in _MODEL_ORDER:
        full_name = model.__table__.name
        op.execute(
            f"ALTER TABLE {full_name} ENABLE ROW LEVEL SECURITY"
        )
        op.execute(
            f"ALTER TABLE {full_name} FORCE ROW LEVEL SECURITY"
        )
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        op.execute(
            f"CREATE POLICY {POLICY_NAME} ON {full_name} "
            f"USING (partition_key = current_setting('app.tenant_id', true)) "
            f"WITH CHECK (partition_key = current_setting('app.tenant_id', true))"
        )


def downgrade() -> None:
    _require_postgresql("Removing release integrity tables")
    from website_management_engine.utils.rls import POLICY_NAME

    for model in reversed(_MODEL_ORDER):
        full_name = model.__table__.name
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        model.__table__.drop(op.get_bind(), checkfirst=True)
