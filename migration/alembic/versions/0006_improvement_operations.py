"""Improvement/operations tables (E-08, phase 7).

Creates the six E-08 entities (GEOObservation, ContentInsight with the
explicit insight_evidence join, EnhancementProposal, GithubRepository,
DomainAssignment) as prefixed tables with composite tenant-scoped
foreign keys and enables+forces RLS with the shared tenant_isolation
policy on each (extending the 0003-0005 pattern; 0002-0005 behavior is
untouched).

Integrity requirements carried by schema and policy (plan §4/§7/§8/§9):
- GEOObservation persists the reported status exactly and replays on
  the observation hash (wme_uq_geo_observation_replay; E-ANA-01:
  GEO unavailability is never a visibility score or a zero).
- ContentInsight records windows and confounder notes verbatim; its
  evidence support is the explicit wme_insight_evidence join (many
  snapshots AND many observations), with partition existence enforced
  by the mutation (missing -> CONFLICT, foreign partition ->
  TENANT_SCOPE_INVALID).
- EnhancementProposal binds the exact insight and baseline content
  version and stays at status proposed until the human-only acceptance
  path flips it (acceptance creates no version and no release
  authorization).
- GithubRepository and DomainAssignment are one-per-mapping records:
  no production, provisioning or provider action is implied (plan §4
  provisioning; wme_uq_github_repository_mapping,
  wme_uq_domain_assignment_mapping).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10
"""
import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from website_management_engine.models.postgresql import (  # noqa: F401,E402
    ContentInsightModel,
    DomainAssignmentModel,
    EnhancementProposalModel,
    GEOObservationModel,
    GithubRepositoryModel,
    InsightEvidenceModel,
)

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# Foreign-key order matters: observations/insights (and the parents
# they FK) -> evidence joins + proposals (they FK insights and
# content versions); mappings only FK sites.
_MODEL_ORDER = (
    GEOObservationModel,
    ContentInsightModel,
    InsightEvidenceModel,
    EnhancementProposalModel,
    GithubRepositoryModel,
    DomainAssignmentModel,
)

_TABLES = tuple(model.__table__.name for model in _MODEL_ORDER)


def _require_postgresql(context: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            f"{context} requires PostgreSQL; refusing to run the "
            "phase-7 improvement/operations migration on a different "
            "backend."
        )


def upgrade() -> None:
    _require_postgresql("Improvement/operations tables")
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
    _require_postgresql("Removing improvement/operations tables")
    from website_management_engine.utils.rls import POLICY_NAME

    for model in reversed(_MODEL_ORDER):
        full_name = model.__table__.name
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        model.__table__.drop(op.get_bind(), checkfirst=True)
