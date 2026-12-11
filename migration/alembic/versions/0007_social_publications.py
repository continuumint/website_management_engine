"""Social publication tables (E-09, phase 8).

Creates the five E-09 entities (SocialAccountConnection,
SocialPostDraft, SocialPostVersion, SocialPublication, and the
append-only SocialPublicationObservation) as prefixed tables with
composite tenant-scoped foreign keys and enables+forces RLS with the
shared tenant_isolation policy on each (extending the 0003-0006
pattern; 0002-0006 behavior is untouched).

Integrity requirements carried by schema and policy (plan §4/§7/§9):
- SocialAccountConnection is one person-provisioned mapping per (site,
  platform, account); the credential column stores a reference only
  (wme_uq_social_account_connection_mapping).
- SocialPostVersion dedupes on the exact draft content hash (wme_uq_
  social_post_version_hash); a draft edit freezes to a different hash,
  which voids decisions recorded against the prior hash.
- SocialPublication is one fenced claim per (version, destination);
  each destination owns independent state (E-SOC-01). Unknown outcomes
  park the row in pending_reconciliation and nothing auto-marks the
  write failed (E-OPS-01).
- SocialPublicationObservation is append-only and replays on the
  observation hash (wme_uq_social_observation_replay).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-10
"""
import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from website_management_engine.models.postgresql import (  # noqa: F401,E402
    SocialAccountConnectionModel,
    SocialPostDraftModel,
    SocialPostVersionModel,
    SocialPublicationModel,
    SocialPublicationObservationModel,
)

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# FK order: mappings and drafts (site parents) -> versions (draft FK)
# -> publications (version FK) -> observations (publication FK).
_MODEL_ORDER = (
    SocialAccountConnectionModel,
    SocialPostDraftModel,
    SocialPostVersionModel,
    SocialPublicationModel,
    SocialPublicationObservationModel,
)

_TABLES = tuple(model.__table__.name for model in _MODEL_ORDER)


def _require_postgresql(context: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            f"{context} requires PostgreSQL; refusing to run the "
            "phase-8 social publication migration on a different "
            "backend."
        )


def upgrade() -> None:
    _require_postgresql("Social publication tables")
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
    _require_postgresql("Removing social publication tables")
    from website_management_engine.utils.rls import POLICY_NAME

    for model in reversed(_MODEL_ORDER):
        full_name = model.__table__.name
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        model.__table__.drop(op.get_bind(), checkfirst=True)
