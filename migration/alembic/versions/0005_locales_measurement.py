"""Locale/measurement tables (E-07, phases 5-6).

Creates the four E-07 entities as prefixed tables with composite
tenant-scoped foreign keys and enables+forces RLS with the shared
tenant_isolation policy on each (extending the 0003/0004 pattern;
0002-0004 behavior is untouched).

Integrity requirements carried by schema and policy (plan §4/§7/§9):
- TranslationPolicyVersion rows are append-only history keyed by
  (site, version); the current pointer is the row with status
  current (wme_uq_policy_site_version).
- Artifact dedupes deterministically on (site, kind, locale, content
  hash) through wme_uq_artifact_dedupe (NULL-safe dedupe key).
- AnalyticsConnection stores a credential reference, never a secret,
  and is unique per (site, source, property_ref).
- MetricsSnapshot records complete/missing_sources exactly and
  replays on the snapshot hash (wme_uq_snapshot_replay; E-ANA-01:
  missing/stale sources stay explicit, unavailability is never a
  zero).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10
"""
import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from website_management_engine.models.postgresql import (  # noqa: F401,E402
    AnalyticsConnectionModel,
    ArtifactModel,
    MetricsSnapshotModel,
    TranslationPolicyVersionModel,
)

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# Foreign-key order matters: policy/artifact/connection -> snapshots
# (snapshots FK the connections).
_MODEL_ORDER = (
    TranslationPolicyVersionModel,
    ArtifactModel,
    AnalyticsConnectionModel,
    MetricsSnapshotModel,
)

_TABLES = tuple(model.__table__.name for model in _MODEL_ORDER)


def _require_postgresql(context: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            f"{context} requires PostgreSQL; refusing to run the "
            "phase-5/6 locale/measurement migration on a different "
            "backend."
        )


def upgrade() -> None:
    _require_postgresql("Locale/measurement tables")
    bind = op.get_bind()
    for model in _MODEL_ORDER:
        model.__table__.create(bind, checkfirst=True)
    from website_management_engine.utils.rls import POLICY_NAME

    for full_name in _TABLES:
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
    _require_postgresql("Removing locale/measurement tables")
    from website_management_engine.utils.rls import POLICY_NAME

    for model in reversed(_MODEL_ORDER):
        full_name = model.__table__.name
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        model.__table__.drop(op.get_bind(), checkfirst=True)
