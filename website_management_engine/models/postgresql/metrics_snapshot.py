# -*- coding: utf-8 -*-
"""MetricsSnapshot model (E-07, phase 6): aggregate, non-PII evidence.

A snapshot is a *record*, not an interpretation: ``complete`` and
``missing_sources`` persist exactly as recorded (plan §9 E-ANA-01 —
missing/stale sources stay explicit, unavailability never becomes a
zero metric; interpretation lives elsewhere). The input contract is
validated at the mutation boundary: PII-shaped keys or values are
rejected and nothing is stored.

Replay converges on (connection, source, window, data hash): a
re-recorded identical snapshot returns the existing row via
``wme_uq_snapshot_replay``.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class MetricsSnapshotModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("metrics_snapshots")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    snapshot_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    analytics_connection_uuid = Column(String(64), nullable=False)
    source = Column(String(64), nullable=False)
    window_start = Column(TIMESTAMP(timezone=True))
    window_end = Column(TIMESTAMP(timezone=True))
    timezone = Column(String(64), nullable=False)
    data = Column(JSON, nullable=False, default=dict)
    complete = Column(Boolean, nullable=False)
    missing_sources = Column(JSON, nullable=False, default=list)
    snapshot_hash = Column(String(64), nullable=False)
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
            "fk_metrics_snapshot_site",
        ),
        tenant_fk(
            ["partition_key", "analytics_connection_uuid"],
            "analytics_connections",
            "fk_metrics_snapshot_connection",
            remote_columns=["partition_key", "connection_uuid"],
        ),
        UniqueConstraint(
            "partition_key",
            "snapshot_hash",
            name=prefixed_index("uq_snapshot_replay"),
        ),
        Index(
            prefixed_index("idx_snapshot_site_source"),
            "partition_key",
            "site_uuid",
            "source",
        ),
    )


__all__ = ["MetricsSnapshotModel"]
