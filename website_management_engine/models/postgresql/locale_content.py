# -*- coding: utf-8 -*-
"""LocaleContent model (E-05, plan §4): the mutable per-locale draft of
one document. One row per (document, locale); lineage to versions is
carried by ContentVersion rows, never by editing history here."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    JSON,
    Index,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

LOCALE_CONTENT_STATUSES = ("draft",)


class LocaleContentModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("locale_contents")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    locale_content_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    document_uuid = Column(String(64), nullable=False)
    locale = Column(String(16), nullable=False, default="en")
    status = Column(String(16), nullable=False, default="draft")
    content = Column(
        JSON, nullable=False, default=dict
    )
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
            "fk_locale_content_site",
        ),
        tenant_fk(
            ["partition_key", "document_uuid"],
            "content_documents",
            "fk_locale_content_document",
        ),
        UniqueConstraint(
            "partition_key",
            "document_uuid",
            "locale",
            name=prefixed_index("uq_locale_content_document_locale"),
        ),
        Index(
            prefixed_index("idx_locale_content_document"),
            "partition_key",
            "document_uuid",
        ),
    )


__all__ = ["LocaleContentModel"]
