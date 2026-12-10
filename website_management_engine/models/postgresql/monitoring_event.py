# -*- coding: utf-8 -*-
"""MonitoringEvent model: detects, never approves (S2-3, architecture
§17.1).

Subject hashing keeps identifiers non-reversible; details payloads are
redacted by construction. Generation dedupes per subject+trigger.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    JSON,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

MONITORING_STATUSES = ("open", "investigating", "resolved")


class MonitoringEventModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("monitoring_events")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    event_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64))
    trigger = Column(String(64), nullable=False)
    subject_type = Column(String(64), nullable=False)
    subject_hash = Column(String(64), nullable=False)
    generation = Column(Integer, nullable=False, default=0)
    detail = Column(JSON, nullable=False, default=dict)
    status = Column(String(16), nullable=False, default="open")
    created_by = Column(String(128), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_by = Column(String(128), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        server_onupdate=func.now(),
    )

    @declared_attr
    def __table_args__(cls):
        return (
            tenant_fk(
                ["partition_key", "site_uuid"],
                "sites",
                "fk_monitoring_site",
                ondelete="SET NULL",
            ),
            UniqueConstraint(
                "partition_key",
                "subject_hash",
                "trigger",
                "generation",
                name=prefixed_index("uq_monitoring_generation"),
            ),
            Index(
                prefixed_index("idx_monitoring_status"),
                "partition_key",
                "site_uuid",
                "status",
            ),
        )


__all__ = ["MonitoringEventModel", "MONITORING_STATUSES"]
