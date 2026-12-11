# -*- coding: utf-8 -*-
"""AnalyticsConnection model (E-07, phase 6).

Authorized property mapping for measurement reads. ``credential_ref``
stores a secret *reference* only; the mutation rejects a value that
looks like an inline secret (E-PII-01 sibling rule, plan §4: store
secret references rather than secrets). One mapping per
(site, source, property_ref): replaying the identical mapping returns
the existing row.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class AnalyticsConnectionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("analytics_connections")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    connection_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    source = Column(String(64), nullable=False)
    property_ref = Column(String(255), nullable=False)
    credential_ref = Column(String(255), nullable=False)
    mapping_notes = Column(JSON)
    duplicate_window_hours = Column(Integer, nullable=False, default=24)
    status = Column(String(16), nullable=False, default="active")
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
            "fk_analytics_connection_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "source",
            "property_ref",
            name=prefixed_index("uq_analytics_connection_property"),
        ),
        Index(
            prefixed_index("idx_analytics_connection_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["AnalyticsConnectionModel"]
