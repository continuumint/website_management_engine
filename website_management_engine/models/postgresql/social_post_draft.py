# -*- coding: utf-8 -*-
"""SocialPostDraft model (E-09, plan §4): one editable platform-scoped
post draft. Edits bump ``revision``; freezing copies the draft body,
media references and link metadata into an immutable version whose
hash binds the exact revision content (plan §9: content/account edits
invalidate authorization)."""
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
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class SocialPostDraftModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("social_post_drafts")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    draft_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    tenant_uuid = Column(String(64), nullable=False)
    platform = Column(String(16), nullable=False)
    body = Column(Text, nullable=False)
    media_refs = Column(JSON, nullable=False, default=list)
    link_metadata = Column(JSON)
    status = Column(String(16), nullable=False, default="draft")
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
        tenant_fk(["partition_key", "site_uuid"], "sites", "fk_social_post_draft_site"),
        Index(
            prefixed_index("idx_social_post_draft_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["SocialPostDraftModel"]
