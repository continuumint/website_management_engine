# -*- coding: utf-8 -*-
"""ContentInsight model (E-08, phase 7): interpretation over evidence.

An insight records the hypothesis, the baseline/comparison windows and
the confounder notes **verbatim** (paid/social/seasonality labels stay
attached, plan §8). It never asserts a causal improvement: the reading
lives with the human review that consumes it. Evidence support is
many-to-many over MetricsSnapshot and GEOObservation; the join rows
live in ``insight_evidence``.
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
    TIMESTAMP,
    Text,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class ContentInsightModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("content_insights")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    insight_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    hypothesis = Column(Text, nullable=False)
    baseline_window_start = Column(TIMESTAMP(timezone=True))
    baseline_window_end = Column(TIMESTAMP(timezone=True))
    comparison_window_start = Column(TIMESTAMP(timezone=True))
    comparison_window_end = Column(TIMESTAMP(timezone=True))
    baseline_content_version_uuid = Column(String(64))
    confounder_notes = Column(JSON)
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
            "fk_content_insight_site",
        ),
        tenant_fk(
            ["partition_key", "baseline_content_version_uuid"],
            "content_versions",
            "fk_content_insight_baseline_version",
            remote_columns=["partition_key", "version_uuid"],
        ),
        Index(
            prefixed_index("idx_content_insight_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["ContentInsightModel"]
