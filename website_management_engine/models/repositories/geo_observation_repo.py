# -*- coding: utf-8 -*-
"""GEOObservation repository (E-08, phase 7): GEO citation evidence.

``record_observation`` persists the reported status exactly (E-ANA-01:
unavailability never becomes a zero or a score) and replays an
identical (site, query_cohort, locale, surface, observed_at, status)
call onto the existing row via the observation hash.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.geo_observation import (
    GEO_OBSERVATION_STATUSES,
    GEOObservationModel,
)
from ...types.insight import (
    GEOObservationListType,
    GEOObservationType,
)
from ...utils.crypto import content_hash
from ...utils.errors import CONFLICT, EngineError
from .pg_base import PGEntityRepository


def observation_hash_for(
    *,
    site_uuid: str,
    query_cohort: str,
    locale: Optional[str],
    surface: Optional[str],
    status: str,
    observed_at: Optional[datetime.datetime],
) -> str:
    return content_hash(
        {
            "site_uuid": site_uuid,
            "query_cohort": query_cohort,
            "locale": locale,
            "surface": surface,
            "status": status,
            "observed_at": (
                observed_at.isoformat() if observed_at else None
            ),
        }
    )


class GEOObservationPGRepository(PGEntityRepository):
    model_class = GEOObservationModel
    key_attribute = "observation_uuid"
    type_class = GEOObservationType
    list_type_class = GEOObservationListType
    list_field_name = "geo_observation_list"
    entity_name = "geo_observation"
    LIST_FILTERS = ("site_uuid", "status")

    def find_by_hash(
        self, partition_key: str, observation_hash: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(GEOObservationModel)
            .filter(
                GEOObservationModel.partition_key == partition_key,
                GEOObservationModel.observation_hash == observation_hash,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def record_observation(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        query_cohort: str,
        locale: Optional[str],
        surface: Optional[str],
        status: str,
        observed_at: Optional[datetime.datetime],
        citation_refs: list,
        evidence_notes: Optional[dict],
        actor: dict,
    ) -> Tuple[Any, bool]:
        status = str(status).strip()
        if status not in GEO_OBSERVATION_STATUSES:
            raise EngineError(
                CONFLICT,
                f"status must be one of {list(GEO_OBSERVATION_STATUSES)}; "
                f"got {status!r}",
            )
        digest = observation_hash_for(
            site_uuid=site_uuid,
            query_cohort=query_cohort,
            locale=locale,
            surface=surface,
            status=status,
            observed_at=observed_at,
        )
        existing = self.find_by_hash(partition_key, digest)
        if existing is not None:
            return existing, False

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = GEOObservationModel(
            partition_key=partition_key,
            observation_uuid=uuid4().hex,
            site_uuid=site_uuid,
            query_cohort=query_cohort,
            locale=locale,
            surface=surface,
            status=status,
            observed_at=observed_at,
            citation_refs=list(citation_refs or []),
            evidence_notes=evidence_notes,
            observation_hash=digest,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["GEOObservationPGRepository", "observation_hash_for"]
