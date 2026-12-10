# -*- coding: utf-8 -*-
"""OutboxEvent model: local transactional outbox (S2-3, plan §7).

Inserted in the same transaction as the domain change it describes;
no broker exists in this system. ``dedupe_key`` is scoped by partition,
operation, and subject so concurrent replays converge on one event.
Payloads are redacted references — no contact fields, ever (E-PII-01).
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    JSON,
    Column,
    DateTime,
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

OUTBOX_STATUSES = ("pending", "dispatched")


class OutboxEventModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("outbox_events")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    event_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64))
    operation = Column(String(64), nullable=False)
    subject_type = Column(String(64), nullable=False)
    subject_uuid = Column(String(64), nullable=False)
    subject_hash = Column(String(64), nullable=False)
    dedupe_key = Column(String(255), nullable=False)
    payload_hash = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False, default=dict)
    status = Column(String(16), nullable=False, default="pending")
    attempts = Column(Integer, nullable=False, default=0)
    dispatched_at = Column(DateTime(timezone=True))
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
                "fk_outbox_site",
                ondelete="SET NULL",
            ),
            UniqueConstraint(
                "partition_key",
                "dedupe_key",
                name=prefixed_index("uq_outbox_dedupe"),
            ),
            Index(
                prefixed_index("idx_outbox_status"),
                "partition_key",
                "status",
                "created_at",
            ),
        )


__all__ = ["OutboxEventModel", "OUTBOX_STATUSES"]
