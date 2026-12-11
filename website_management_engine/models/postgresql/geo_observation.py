# -*- coding: utf-8 -*-
"""GEOObservation model (E-08, phase 7): GEO citation evidence.

An observation is a *record*, not an interpretation: ``status`` is
persisted exactly as reported (cited | not-observed | unavailable |
not-checked) and unavailability never becomes a visibility score or a
zero (plan §9 E-ANA-01). ``citation_refs`` records optional
provenance; ``evidence_notes`` carries the raw observation notes.

Replay converges on (site, query_cohort, locale, surface, observed_at,
status): a re-recorded identical observation returns the existing row
via ``wme_uq_geo_observation_replay`` (the hash key makes the nullable
locale/surface participate in dedupe the way PostgreSQL NULL rules
cannot).
"""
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

GEO_OBSERVATION_STATUSES = (
    "cited",
    "not-observed",
    "unavailable",
    "not-checked",
)


class GEOObservationModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("geo_observations")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    observation_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    query_cohort = Column(String(255), nullable=False)
    locale = Column(String(32))
    surface = Column(String(64))
    status = Column(String(32), nullable=False)
    observed_at = Column(TIMESTAMP(timezone=True))
    citation_refs = Column(JSON, nullable=False, default=list)
    evidence_notes = Column(JSON)
    observation_hash = Column(String(64), nullable=False)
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
            "fk_geo_observation_site",
        ),
        UniqueConstraint(
            "partition_key",
            "observation_hash",
            name=prefixed_index("uq_geo_observation_replay"),
        ),
        Index(
            prefixed_index("idx_geo_observation_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["GEOObservationModel", "GEO_OBSERVATION_STATUSES"]
