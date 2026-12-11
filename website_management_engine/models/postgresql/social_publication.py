# -*- coding: utf-8 -*-
"""SocialPublication model (E-09, plan §4/§9): one fenced publication
claim for one (version, destination) pair. Each destination owns its
independent row (E-SOC-01: one destination's success must not conceal
another's outcome). The claim carries a fence token (stored as its
SHA-256, plaintext shipped once) and a single-writer lease.
``pending_reconciliation`` is the plan §9 state: an unknown observation
never proves the write failed, so the publication waits for human
reconciliation instead of being auto-marked failed (E-OPS-01)."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKeyConstraint,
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

SOCIAL_PUBLICATION_STATUSES = (
    "running",
    "posted",
    "failed",
    "pending_reconciliation",
)
PUBLICATION_RESULTS = ("posted", "failed", "unknown")
RECONCILIATION_FINDINGS = ("posted", "not-found", "still-ambiguous")
SOCIAL_LEASE_SECONDS = 600


class SocialPublicationModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("social_publications")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    publication_uuid = Column(String(64), nullable=False, primary_key=True)
    version_uuid = Column(String(64), nullable=False)
    draft_uuid = Column(String(64), nullable=False)
    site_uuid = Column(String(64), nullable=False)
    destination = Column(String(255), nullable=False)
    platform = Column(String(16), nullable=False)
    post_hash = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="running")
    outcome = Column(String(16))
    provider_refs = Column(JSON, nullable=False, default=list)
    observation_evidence = Column(JSON)
    reconciliation = Column(JSON)
    fence_token_hash = Column(String(64), nullable=False)
    lease_seconds = Column(Integer, nullable=False, default=600)
    lease_expires_at = Column(DateTime(timezone=True), nullable=False)
    started_by = Column(String(128), nullable=False)
    completed_at = Column(TIMESTAMP(timezone=True))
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
            ["partition_key", "version_uuid"],
            "social_post_versions",
            "fk_social_publication_version",
        ),
        tenant_fk(["partition_key", "site_uuid"], "sites", "fk_social_publication_site"),
        # One claim per (version, destination): beginSocialPublication
        # replays it; each destination independently owns its row (E-SOC-01).
        UniqueConstraint(
            "partition_key",
            "version_uuid",
            "destination",
            name=prefixed_index("uq_social_publication_destination"),
        ),
        Index(
            prefixed_index("idx_social_publication_status"),
            "partition_key",
            "status",
        ),
    )


__all__ = [
    "SocialPublicationModel",
    "SOCIAL_PUBLICATION_STATUSES",
    "PUBLICATION_RESULTS",
    "RECONCILIATION_FINDINGS",
    "SOCIAL_LEASE_SECONDS",
]
