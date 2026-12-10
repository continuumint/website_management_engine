# -*- coding: utf-8 -*-
"""Site model: a Git-authoritative website owned by one tenant (S2-1)."""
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


class SiteModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("sites")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False, primary_key=True)
    tenant_uuid = Column(String(64), nullable=False)
    origin = Column(String(255), nullable=False)
    allowed_locales = Column(JSON, nullable=False, default=list)
    source_locale = Column(String(16), nullable=False, default="en")
    # authority_mode: "git-shadow" per architecture §15.2.
    authority_mode = Column(String(32), nullable=False, default="git-shadow")
    active_config_version_uuid = Column(String(64))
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
            ["partition_key", "tenant_uuid"],
            "tenants",
            "fk_site_tenant",
        ),
        UniqueConstraint(
            "partition_key",
            "origin",
            name=prefixed_index("uq_site_origin"),
        ),
        Index(prefixed_index("idx_site_tenant"), "partition_key", "tenant_uuid"),
        Index(
            prefixed_index("idx_site_active_config"),
            "partition_key",
            "active_config_version_uuid",
        ),
    )


__all__ = ["SiteModel"]
