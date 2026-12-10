# -*- coding: utf-8 -*-
"""LeadHandoff model: recovery record for one confirmed submission (S2-2).

Exactly the plan §4.1 attributes: ``submission_key``,
``confirmed_payload_hmac``, ``consent_policy_version``,
``remote_receipt_reference``, ``recovery_state``. No contact PII
columns exist on this table or anywhere in this engine (E-PII-01);
The Marketing Engine lead row is a remote service resource, not a
cross-database foreign key.

Unique ``submission_key`` per marketing connection pins the transport
idempotency identity: exact retries converge on one handoff outcome;
a key reuse with a changed payload conflicts.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    String,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class LeadHandoffModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("lead_handoffs")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    handoff_uuid = Column(String(64), nullable=False, primary_key=True)
    session_uuid = Column(String(64), nullable=False)
    site_uuid = Column(String(64), nullable=False)
    marketing_connection_uuid = Column(String(64), nullable=False)
    submission_key = Column(String(128), nullable=False)
    confirmed_payload_hmac = Column(String(64), nullable=False)
    consent_policy_version = Column(String(64), nullable=False)
    remote_receipt_reference = Column(String(255))
    recovery_state = Column(String(32), nullable=False, default="Prepared")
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
            "fk_lead_handoff_site",
        ),
        tenant_fk(
            ["partition_key", "session_uuid"],
            "assistant_sessions",
            "fk_lead_handoff_session",
        ),
        tenant_fk(
            ["partition_key", "marketing_connection_uuid"],
            "marketing_connections",
            "fk_lead_handoff_connection",
            remote_columns=["partition_key", "connection_uuid"],
        ),
        UniqueConstraint(
            "partition_key",
            "marketing_connection_uuid",
            "submission_key",
            name=prefixed_index("uq_handoff_submission_key"),
        ),
        Index(
            prefixed_index("idx_handoff_session"),
            "partition_key",
            "session_uuid",
        ),
        Index(
            prefixed_index("idx_handoff_recovery_state"),
            "partition_key",
            "recovery_state",
        ),
    )


__all__ = ["LeadHandoffModel"]
