# -*- coding: utf-8 -*-
"""SocialPostVersion model (E-09, plan §4): one immutable frozen copy of
a social post draft. ``post_hash`` is computed over the platform-bound
content (body + media references + link metadata); any later draft edit
freezes to a different hash, so the v0.3 decisions recorded against the
prior hash stop authorizing (E-05 hash-chain; no tombstone needed)."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class SocialPostVersionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("social_post_versions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    version_uuid = Column(String(64), nullable=False, primary_key=True)
    draft_uuid = Column(String(64), nullable=False)
    site_uuid = Column(String(64), nullable=False)
    tenant_uuid = Column(String(64), nullable=False)
    platform = Column(String(16), nullable=False)
    body = Column(Text, nullable=False)
    media_refs = Column(JSON, nullable=False, default=list)
    link_metadata = Column(JSON)
    post_hash = Column(String(64), nullable=False)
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
            ["partition_key", "draft_uuid"],
            "social_post_drafts",
            "fk_social_post_version_draft",
        ),
        tenant_fk(["partition_key", "site_uuid"], "sites", "fk_social_post_version_site"),
        # Dedupe on the exact draft content hash: an identical freeze
        # call replays the same version instead of a second one.
        UniqueConstraint(
            "partition_key",
            "draft_uuid",
            "post_hash",
            name=prefixed_index("uq_social_post_version_hash"),
        ),
        Index(
            prefixed_index("idx_social_post_version_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["SocialPostVersionModel"]
