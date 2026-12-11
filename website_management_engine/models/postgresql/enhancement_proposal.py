# -*- coding: utf-8 -*-
"""EnhancementProposal model (E-08, phase 7): a draft proposal, never a
release artifact.

A proposal binds the exact insight and baseline content version, keeps
``status`` at ``proposed`` (the plan's "draft") until a human accepts,
and carries the proposed text plus limitations verbatim. Acceptance is
the human-only path (``acceptEnhancementProposal``) and produces a
reviewable draft through the content mutation path — no version, no
publish, no release authorization.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    Text,
    TIMESTAMP,
    func,
)
from sqlalchemy.ext.declarative import declared_attr


from .base import Base, prefixed_index, prefixed_table, tenant_fk

PROPOSAL_STATUSES = ("proposed", "accepted")


class EnhancementProposalModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("enhancement_proposals")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    proposal_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    insight_uuid = Column(String(64), nullable=False)
    baseline_content_version_uuid = Column(String(64), nullable=False)
    target_content_version_uuid = Column(String(64))
    proposed_text = Column(Text, nullable=False)
    limitations = Column(JSON)
    status = Column(String(32), nullable=False, default="proposed")
    revision = Column(BigInteger, nullable=False, default=0)
    created_by = Column(String(128), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_by = Column(String(128), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        server_onupdate=func.now(),
    )

    __table_args__ = (
        tenant_fk(
            ["partition_key", "site_uuid"],
            "sites",
            "fk_enhancement_proposal_site",
        ),
        tenant_fk(
            ["partition_key", "insight_uuid"],
            "content_insights",
            "fk_enhancement_proposal_insight",
        ),
        tenant_fk(
            ["partition_key", "baseline_content_version_uuid"],
            "content_versions",
            "fk_enhancement_proposal_baseline_version",
            remote_columns=["partition_key", "version_uuid"],
        ),
        # Nullable column: MATCH SIMPLE skips the check when NULL, so a
        # proposal without a target version never constrains one.
        tenant_fk(
            ["partition_key", "target_content_version_uuid"],
            "content_versions",
            "fk_enhancement_proposal_target_version",
            remote_columns=["partition_key", "version_uuid"],
        ),
        Index(
            prefixed_index("idx_enhancement_proposal_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["EnhancementProposalModel", "PROPOSAL_STATUSES"]
