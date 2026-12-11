# -*- coding: utf-8 -*-
"""ContentVersion model (E-05, plan §4): an immutable content snapshot.

There is no update path: rows are inserted only, keyed by content hash.
A same-content snapshot creation replays on the existing row instead of
duplicating it (``wme_uq_version_content_hash``). Provenance is
recorded on the row: source type, source reference (for imports the
pinned commit) and the source hash. Edits invalidate affected
authorization because a decision binds the exact content hash."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    JSON,
    Index,
    Integer,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

SOURCE_TYPES = ("manual", "git_shadow")


class ContentVersionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("content_versions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    version_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    document_uuid = Column(String(64), nullable=False)
    locale_content_uuid = Column(String(64), nullable=False)
    locale = Column(String(16), nullable=False, default="en")
    version_no = Column(Integer, nullable=False)
    content_hash = Column(String(64), nullable=False)
    content = Column(
        JSON, nullable=False, default=dict
    )
    source_type = Column(String(32), nullable=False, default="manual")
    source_ref = Column(String(512))
    source_hash = Column(String(64))
    # Snapshot rows are append-only: created_* are the only audit
    # columns; updated_* and revision exist for the shared projection
    # pattern and are never mutated.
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
            "fk_content_version_site",
        ),
        tenant_fk(
            ["partition_key", "document_uuid"],
            "content_documents",
            "fk_content_version_document",
        ),
        tenant_fk(
            ["partition_key", "locale_content_uuid"],
            "locale_contents",
            "fk_content_version_locale_content",
        ),
        UniqueConstraint(
            "partition_key",
            "locale_content_uuid",
            "content_hash",
            name=prefixed_index("uq_version_content_hash"),
        ),
        Index(
            prefixed_index("idx_content_version_document"),
            "partition_key",
            "document_uuid",
        ),
        Index(
            prefixed_index("idx_content_version_hash"),
            "partition_key",
            "content_hash",
        ),
    )


__all__ = ["ContentVersionModel"]
