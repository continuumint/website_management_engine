# -*- coding: utf-8 -*-
"""ImportBatch model (E-05, plan §4): one pinned-commit shadow import.

Idempotency is structural: the dedupe key covers tenant, site, source
type, pinned commit and source hash, so re-importing an already-applied
batch is a replay, not a second batch."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class ImportBatchModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("import_batches")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    batch_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    source_type = Column(String(32), nullable=False, default="git")
    source_ref = Column(String(512))
    pinned_commit = Column(String(64), nullable=False)
    source_hash = Column(String(64), nullable=False)
    document_count = Column(Integer, nullable=False, default=0)
    status = Column(String(16), nullable=False, default="completed")
    dedupe_key = Column(String(192), nullable=False)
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
            "fk_import_batch_site",
        ),
        UniqueConstraint(
            "partition_key",
            "dedupe_key",
            name=prefixed_index("uq_import_batch_dedupe"),
        ),
        Index(
            prefixed_index("idx_import_batch_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["ImportBatchModel"]
