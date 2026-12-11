# -*- coding: utf-8 -*-
"""Teaser model (E-05, plan §4): one per-locale teaser for a document
(listing/search surface), kept out of the content snapshot itself."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class TeaserModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("teasers")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    teaser_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    document_uuid = Column(String(64), nullable=False)
    locale = Column(String(16), nullable=False, default="en")
    headline = Column(String(255), nullable=False)
    teaser_content = Column(JSON, nullable=False, default=dict)
    status = Column(String(16), nullable=False, default="draft")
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
            "fk_teaser_site",
        ),
        tenant_fk(
            ["partition_key", "document_uuid"],
            "content_documents",
            "fk_teaser_document",
        ),
        UniqueConstraint(
            "partition_key",
            "document_uuid",
            "locale",
            name=prefixed_index("uq_teaser_document_locale"),
        ),
        Index(
            prefixed_index("idx_teaser_document"),
            "partition_key",
            "document_uuid",
        ),
    )


__all__ = ["TeaserModel"]
