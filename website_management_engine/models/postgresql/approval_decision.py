# -*- coding: utf-8 -*-
"""ApprovalDecision model (E-05 human review, plan §5/§7): the recorded
human decision, bound to the exact subject hash that the request
carried and to the server-derived human principal. Agent actors are
structurally rejected before any row is written."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

DECISION_ACTIONS = ("approve", "reject")


class ApprovalDecisionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("approval_decisions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    decision_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    request_uuid = Column(String(64), nullable=False)
    subject_type = Column(String(32), nullable=False, default="content_version")
    subject_uuid = Column(String(64), nullable=False)
    subject_hash = Column(String(64), nullable=False)
    action = Column(String(16), nullable=False)
    destination = Column(String(255))
    decided_by = Column(String(128), nullable=False)
    actor_kind = Column(String(16), nullable=False, default="person")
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
            "fk_approval_decision_site",
        ),
        tenant_fk(
            ["partition_key", "request_uuid"],
            "decision_requests",
            "fk_approval_decision_request",
        ),
        UniqueConstraint(
            "partition_key",
            "request_uuid",
            name=prefixed_index("uq_approval_decision_request"),
        ),
        Index(
            prefixed_index("idx_approval_decision_subject"),
            "partition_key",
            "subject_type",
            "subject_uuid",
        ),
    )


__all__ = ["ApprovalDecisionModel"]
