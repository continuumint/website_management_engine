# -*- coding: utf-8 -*-
"""ReleaseItem model (E-06, plan §4): one immutable line of a frozen
manifest. Each item binds the subject to its exact content hash and
exact version string; freezing refuses a manifest whose items miss
either binding (E-REL-01 exact-byte contract)."""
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

RELEASE_ITEM_TYPES = ("content_version",)


class ReleaseItemModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("release_items")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    item_uuid = Column(String(64), nullable=False, primary_key=True)
    manifest_uuid = Column(String(64), nullable=False)
    item_index = Column(Integer, nullable=False)
    item_type = Column(String(32), nullable=False, default="content_version")
    subject_uuid = Column(String(64), nullable=False)
    subject_hash = Column(String(64), nullable=False)
    exact_version = Column(String(255), nullable=False)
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
            ["partition_key", "manifest_uuid"],
            "release_manifests",
            "fk_release_item_manifest",
        ),
        UniqueConstraint(
            "partition_key",
            "manifest_uuid",
            "item_type",
            "subject_uuid",
            name=prefixed_index("uq_release_item_subject"),
        ),
        Index(
            prefixed_index("idx_release_item_manifest"),
            "partition_key",
            "manifest_uuid",
        ),
    )


__all__ = ["ReleaseItemModel"]
