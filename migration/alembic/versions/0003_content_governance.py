"""Content governance and human review tables (E-05, phase 3).

Creates the ten E-05 entities as prefixed tables with composite
tenant-scoped foreign keys and enables+forces RLS with the shared
tenant_isolation policy on each (extending the 0002 pattern; the
policy tuple lives only here because 0002 ran before these tables
existed).

Integrity requirements carried by schema and policy (plan §4/§5):
- ContentVersion rows are insert-only (content-hash idempotency via
  wme_uq_version_content_hash); no mutation path changes a snapshot.
- ImportBatch dedupe key (tenant/site/source type/pinned commit/source
  hash) makes shadow imports repeatable.
- DecisionRequest pins the subject hash; ApprovalDecision is one per
  request and binds the exact subject hash to the server-derived human
  actor (agents rejected at the mutation guard).

Revision ID: 0003
Revises: 0002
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
from website_management_engine.models.postgresql import (  # noqa: F401,E402
    ApprovalDecisionModel,
    ContentCollectionModel,
    ContentDocumentModel,
    ContentVersionModel,
    DecisionRequestModel,
    HumanActionModel,
    ImportBatchModel,
    LocaleContentModel,
    MediaAssetModel,
    TeaserModel,
)

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Foreign-key order matters: collections -> documents -> locale drafts
# -> versions, then asset/teaser/import subjects, then decision
# requests -> approval decisions -> human actions.
_MODEL_ORDER = (
    ContentCollectionModel,
    ContentDocumentModel,
    LocaleContentModel,
    ContentVersionModel,
    MediaAssetModel,
    TeaserModel,
    ImportBatchModel,
    DecisionRequestModel,
    ApprovalDecisionModel,
    HumanActionModel,
)

_CONTENT_TABLES = tuple(
    (model.__table__.name for model in _MODEL_ORDER)
)


def _require_postgresql(context: str) -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            f"{context} requires PostgreSQL; refusing to run the "
            "phase-3 isolation migration on a different backend."
        )


def upgrade() -> None:
    _require_postgresql("Content governance tables")
    bind = op.get_bind()
    for model in _MODEL_ORDER:
        model.__table__.create(bind, checkfirst=True)
    from website_management_engine.utils.rls import POLICY_NAME

    for full_name in _CONTENT_TABLES:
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
    _require_postgresql("Removing content governance tables")
    from website_management_engine.utils.rls import POLICY_NAME

    for model in reversed(_MODEL_ORDER):
        full_name = model.__table__.name
        op.execute(f"DROP POLICY IF EXISTS {POLICY_NAME} ON {full_name}")
        model.__table__.drop(op.get_bind(), checkfirst=True)
