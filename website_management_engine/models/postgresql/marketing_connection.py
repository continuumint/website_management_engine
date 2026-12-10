# -*- coding: utf-8 -*-
"""MarketingConnection model: scoped Marketing Engine reference (S2-1).

Maps endpoint/partition/contract for the Marketing local-only intake
and records readiness *evidence only* (plan §6: membership in the
website grants neither lead-PII access nor ad authority; readier-than-
evidence indicators are forbidden).
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    JSON,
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

CONNECTION_STATUSES = ("blocked", "active", "inactive")


class MarketingConnectionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("marketing_connections")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    connection_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    mapped_endpoint = Column(String(255), nullable=False)
    mapped_partition = Column(String(128), nullable=False)
    contract_version = Column(String(32), nullable=False)
    allowed_operations = Column(JSON, nullable=False, default=list)
    readiness_evidence = Column(JSON, nullable=False, default=dict)
    status = Column(String(16), nullable=False, default="blocked")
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
            "fk_marketing_connection_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "mapped_partition",
            name=prefixed_index("uq_connection_partition"),
        ),
        Index(
            prefixed_index("idx_connection_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["MarketingConnectionModel", "CONNECTION_STATUSES"]
