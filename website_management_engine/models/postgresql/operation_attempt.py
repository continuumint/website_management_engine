# -*- coding: utf-8 -*-
"""OperationAttempt model: durable dispatch intent (S2-3).

One row per idempotent operation: the dedupe key scopes it, the
lease/fence pair rejects stale workers, and the deadline bounds the
retry budget. A crashed worker leaves the row resumable (E-LEAD-02).
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table

ATTEMPT_STATUSES = ("pending", "running", "succeeded", "failed", "uncertain")


class OperationAttemptModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("operation_attempts")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    attempt_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64))
    operation = Column(String(64), nullable=False)
    subject_type = Column(String(64), nullable=False)
    subject_uuid = Column(String(64), nullable=False)
    dedupe_key = Column(String(255), nullable=False)
    status = Column(String(16), nullable=False, default="pending")
    lease_owner = Column(String(128))
    lease_expires_at = Column(DateTime(timezone=True))
    fence = Column(Integer, nullable=False, default=0)
    retry_count = Column(Integer, nullable=False, default=0)
    deadline_at = Column(DateTime(timezone=True))
    last_error = Column(String(512))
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

    @declared_attr
    def __table_args__(cls):
        return (
            UniqueConstraint(
                "partition_key",
                "dedupe_key",
                name=prefixed_index("uq_attempt_dedupe"),
            ),
            Index(
                prefixed_index("idx_attempt_subject"),
                "partition_key",
                "subject_type",
                "subject_uuid",
            ),
            Index(
                prefixed_index("idx_attempt_status_lease"),
                "partition_key",
                "status",
                "lease_expires_at",
            ),
        )


__all__ = ["OperationAttemptModel", "ATTEMPT_STATUSES"]
