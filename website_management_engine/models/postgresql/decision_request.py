# -*- coding: utf-8 -*-
"""DecisionRequest model (E-05 human review, plan §5/§7): one pending
review of an exact content subject. The request carries the subject
hash at creation time; a later decision must present the same hash or
is rejected as STALE_SUBJECT (edits invalidate affected authorization).
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    String,
    TIMESTAMP,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

DECISION_REQUEST_STATUSES = ("pending", "decided", "cancelled")
REVIEW_SUBJECT_TYPES = ("content_version",)


class DecisionRequestModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("decision_requests")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    request_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    subject_type = Column(String(32), nullable=False, default="content_version")
    subject_uuid = Column(String(64), nullable=False)
    subject_hash = Column(String(64), nullable=False)
    request_type = Column(String(32), nullable=False, default="content_review")
    requested_by = Column(String(128), nullable=False)
    status = Column(String(16), nullable=False, default="pending")
    resolved_decision_uuid = Column(String(64))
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
            "fk_decision_request_site",
        ),
        Index(
            prefixed_index("idx_decision_request_status"),
            "partition_key",
            "status",
        ),
        Index(
            prefixed_index("idx_decision_request_subject"),
            "partition_key",
            "subject_type",
            "subject_uuid",
        ),
    )


__all__ = ["DecisionRequestModel"]
