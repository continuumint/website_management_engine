# -*- coding: utf-8 -*-
"""Artifact model (E-07, phase 5): deterministic generated output.

Sitemap, ``llms.txt`` and hreflang tables are generated artifacts. A
put dedupes on (site, kind, locale, content hash) via ``dedupe_key``,
so identical regeneration replays the same row instead of appending
history. Provenance records the translation policy and exact content
versions the artifact was generated FROM (source-version lineage).
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    Column,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
    BigInteger,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

# Deterministic generated output kinds (plan §4 Locale/SEO row).
ARTIFACT_KINDS = ("sitemap", "llms.txt", "hreflang")


class ArtifactModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("artifacts")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    artifact_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    kind = Column(String(32), nullable=False)
    locale = Column(String(16))
    generated_from_policy_uuid = Column(String(64))
    generated_from_content_version_uuids = Column(
        JSON, nullable=False, default=list
    )
    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)
    # kind|locale-or-empty|content_hash: NULL-safe uniqueness for the
    # deterministic dedupe contract (Postgres treats NULL locale as a
    # distinct value under a plain unique constraint).
    dedupe_key = Column(String(160), nullable=False)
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
            "fk_artifact_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "dedupe_key",
            name=prefixed_index("uq_artifact_dedupe"),
        ),
        Index(
            prefixed_index("idx_artifact_site_kind"),
            "partition_key",
            "site_uuid",
            "kind",
        ),
    )


__all__ = ["ArtifactModel", "ARTIFACT_KINDS"]
