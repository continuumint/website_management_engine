# -*- coding: utf-8 -*-
"""ContentCollection model (E-05, plan §4): a tenant-scoped grouping of
content documents. Shadow imports reuse an existing collection by slug
instead of creating duplicates (repeatable imports)."""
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


class ContentCollectionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("content_collections")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    collection_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    slug = Column(String(255), nullable=False)
    # How the collection was born: manual authoring or shadow import.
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
            "fk_content_collection_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "slug",
            name=prefixed_index("uq_collection_site_slug"),
        ),
        Index(
            prefixed_index("idx_collection_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["ContentCollectionModel"]
