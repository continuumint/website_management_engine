# -*- coding: utf-8 -*-
"""InsightEvidence join model (E-08, phase 7).

Insight evidence has multi-source cardinality per the plan's note:
one insight is supported by many MetricsSnapshot rows *and* many
GEOObservation rows. A single foreign key cannot span two parent
tables, so this explicit join carries ``evidence_type`` and stores
only the insight FK; the referenced snapshot/observation existence in
the same partition is enforced by ``createContentInsight`` (missing ->
CONFLICT, foreign partition -> TENANT_SCOPE_INVALID).
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    Column,
    ForeignKeyConstraint,
    Index,
    String,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

EVIDENCE_TYPES = ("metrics_snapshot", "geo_observation")


class InsightEvidenceModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("insight_evidence")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    insight_uuid = Column(String(64), nullable=False, primary_key=True)
    evidence_type = Column(String(32), nullable=False, primary_key=True)
    evidence_uuid = Column(String(64), nullable=False, primary_key=True)

    __table_args__ = (
        tenant_fk(
            ["partition_key", "insight_uuid"],
            "content_insights",
            "fk_insight_evidence_insight",
        ),
        Index(
            prefixed_index("idx_insight_evidence_evidence"),
            "partition_key",
            "evidence_type",
            "evidence_uuid",
        ),
    )


__all__ = ["InsightEvidenceModel", "EVIDENCE_TYPES"]
