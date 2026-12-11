# -*- coding: utf-8 -*-
"""SocialPublicationObservation model (E-09, plan §4/§7): one append-only
fenced observation for a social publication. The observation is stored
verbatim (unknown outcomes carry evidence for reconciliation, never an
auto-failure); the deterministic observation hash replays instead of
duplicating a row."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class SocialPublicationObservationModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("social_publication_observations")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    observation_uuid = Column(String(64), nullable=False, primary_key=True)
    publication_uuid = Column(String(64), nullable=False)
    site_uuid = Column(String(64), nullable=False)
    result = Column(String(16), nullable=False)
    provider_refs = Column(JSON, nullable=False, default=list)
    observation = Column(JSON)
    observation_hash = Column(String(64), nullable=False)
    signature = Column(String(255))
    recorded_by = Column(String(128), nullable=False)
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
            ["partition_key", "publication_uuid"],
            "social_publications",
            "fk_social_observation_publication",
        ),
        tenant_fk(["partition_key", "site_uuid"], "sites", "fk_social_observation_site"),
        # Identical observation content replays the original row.
        UniqueConstraint(
            "partition_key",
            "publication_uuid",
            "observation_hash",
            name=prefixed_index("uq_social_observation_replay"),
        ),
        Index(
            prefixed_index("idx_social_observation_publication"),
            "partition_key",
            "publication_uuid",
        ),
    )


__all__ = ["SocialPublicationObservationModel"]
