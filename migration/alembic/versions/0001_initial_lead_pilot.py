"""Initial lead-pilot tables (phase 0-1, ten entities).

Creates the prefixed tables with composite tenant-scoped foreign keys,
the unique submission_key per marketing connection, timestamps and
revisions. Order matters for the foreign keys: tenants -> sites ->
assistant_config_versions / marketing_connections -> assistant_sessions
-> lead_handoffs.

Revision ID: 0001
Revises:
Create Date: 2026-12-10
"""
import os

import sqlalchemy as sa
from alembic import op

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from website_management_engine.models.postgresql.base import (  # noqa: E402
    prefixed_index, prefixed_table,
)
from website_management_engine.models.postgresql import (  # noqa: F402,E501,E402
    AssistantConfigVersionModel,
    AssistantSessionModel,
    LeadHandoffModel,
    MarketingConnectionModel,
    MonitoringEventModel,
    OperationAttemptModel,
    OutboxEventModel,
    SiteModel,
    StateTransitionModel,
    TenantModel,
)

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

_MODEL_ORDER = (
    TenantModel,
    SiteModel,
    AssistantConfigVersionModel,
    MarketingConnectionModel,
    AssistantSessionModel,
    LeadHandoffModel,
    StateTransitionModel,
    OperationAttemptModel,
    OutboxEventModel,
    MonitoringEventModel,
)


def upgrade() -> None:
    bind = op.get_bind()
    for model in _MODEL_ORDER:
        # Models carry prefixed table names, composite tenant-scoped
        # foreign keys, unique constraints (incl. the submission_key
        # uniqueness per marketing connection), timestamps and
        # revisions; Alembic emits the same DDL they declare.
        model.__table__.create(bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    for model in reversed(_MODEL_ORDER):
        model.__table__.drop(bind, checkfirst=True)
