# -*- coding: utf-8 -*-
"""TranslationPolicyVersion model (E-07, phase 5).

Versioned per-site locale policy with current-pointer semantics: every
put inserts a new immutable version row and supersedes the previous
current row for that site. ``stale_after_hours`` marks translation
sources older than the window stale (plan §7: stale translation
sources invalidate the affected authorization downstream; the release
seam reads this pointer).

Rows are append-only history: only the superseded pointer columns are
ever mutated on an existing row.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Index,
    Integer,
    JSON,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

POLICY_STATUSES = ("current", "superseded")


class TranslationPolicyVersionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("translation_policy_versions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    policy_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    version = Column(Integer, nullable=False)
    required_locales = Column(JSON, nullable=False, default=list)
    optional_locales = Column(JSON, nullable=False, default=list)
    stale_after_hours = Column(Integer)
    status = Column(String(16), nullable=False, default="current")
    superseded_by_uuid = Column(String(64))
    has_required_locales = Column(Boolean, nullable=False, default=False)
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
            "fk_translation_policy_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "version",
            name=prefixed_index("uq_policy_site_version"),
        ),
        Index(
            prefixed_index("idx_policy_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["TranslationPolicyVersionModel", "POLICY_STATUSES"]
