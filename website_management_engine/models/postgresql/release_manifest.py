# -*- coding: utf-8 -*-
"""ReleaseManifest model (E-06, plan §4/§7): the frozen, immutable
binding between exact content versions and one authorized deployment
target. ``manifest_hash`` is the SHA-256 over the canonical manifest
content; freezing is deduplicated on it, so an identical freeze call
replays and an edited item set freezes to a different hash. A manifest
never mutates after freeze: re-releases freeze a new manifest, and the
human decision recorded in v0.3 binds the exact hash (plan §7)."""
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

RELEASE_MANIFEST_STATUSES = ("frozen",)


class ReleaseManifestModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("release_manifests")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    manifest_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    target_uuid = Column(String(64), nullable=False)
    title = Column(String(255), nullable=False)
    status = Column(String(16), nullable=False, default="frozen")
    manifest_hash = Column(String(64), nullable=False)
    item_count = Column(Integer, nullable=False, default=0)
    frozen_by = Column(String(128), nullable=False)
    frozen_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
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
            "fk_release_manifest_site",
        ),
        tenant_fk(
            ["partition_key", "target_uuid"],
            "deployment_targets",
            "fk_release_manifest_target",
        ),
        # Content-hash idempotency: one manifest per exact frozen
        # content per tenant (dedupe on freeze, E-REL-01).
        UniqueConstraint(
            "partition_key",
            "manifest_hash",
            name=prefixed_index("uq_release_manifest_hash"),
        ),
        Index(
            prefixed_index("idx_release_manifest_status"),
            "partition_key",
            "status",
        ),
    )


__all__ = ["ReleaseManifestModel"]
