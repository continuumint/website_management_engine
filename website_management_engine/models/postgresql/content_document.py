# -*- coding: utf-8 -*-
"""ContentDocument model (E-05, plan §4): one document inside a
collection, owned by a site. Drafts live on per-locale LocaleContent
rows; the document row itself is the stable identity the review
decision surface addresses."""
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


class ContentDocumentModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("content_documents")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    document_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    collection_uuid = Column(String(64), nullable=False)
    slug = Column(String(255), nullable=False)
    title = Column(String(255), nullable=False)
    document_type = Column(String(32), nullable=False, default="page")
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
            "fk_content_document_site",
        ),
        tenant_fk(
            ["partition_key", "collection_uuid"],
            "content_collections",
            "fk_content_document_collection",
        ),
        UniqueConstraint(
            "partition_key",
            "collection_uuid",
            "slug",
            name=prefixed_index("uq_document_collection_slug"),
        ),
        Index(
            prefixed_index("idx_document_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["ContentDocumentModel"]
