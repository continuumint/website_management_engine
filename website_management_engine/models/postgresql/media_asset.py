# -*- coding: utf-8 -*-
"""MediaAsset model (E-05, plan §4): referenced media, identified by a
content hash in one tenant/site scope. Source references only; no
bytes are stored in the engine."""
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


class MediaAssetModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("media_assets")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    asset_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    asset_type = Column(String(32), nullable=False, default="image")
    source_ref = Column(String(512), nullable=False)
    content_hash = Column(String(64), nullable=False)
    source = Column(String(32), nullable=False, default="manual")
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
            "fk_media_asset_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "content_hash",
            name=prefixed_index("uq_media_asset_content_hash"),
        ),
        Index(
            prefixed_index("idx_media_asset_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["MediaAssetModel"]
