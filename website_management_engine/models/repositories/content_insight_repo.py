# -*- coding: utf-8 -*-
"""ContentInsight repository (E-08, phase 7): interpretation over
evidence with explicit multi-source evidence joins.

``create_insight`` verifies every referenced evidence uuid before any
row is staged: a uuid that exists in this partition is joined
(existence required; missing -> CONFLICT), a uuid that resolves to
another tenant partition is rejected with TENANT_SCOPE_INVALID.
Windows and confounder notes are stored verbatim — never summarized,
never re-filled (plan §8; in the E-ANA-01 spirit: missing data blocks
conclusions, it is not replaced by a value). Under runtime RLS a
foreign-partition row is invisible and the check fails closed to
CONFLICT — either way the insight never references evidence outside
the partition.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.content_insight import ContentInsightModel
from ..postgresql.content_version import ContentVersionModel
from ..postgresql.geo_observation import GEOObservationModel
from ..postgresql.insight_evidence import (
    EVIDENCE_TYPES,
    InsightEvidenceModel,
)
from ..postgresql.metrics_snapshot import MetricsSnapshotModel
from ...types.insight import (
    ContentInsightListType,
    ContentInsightType,
)
from ...utils.errors import CONFLICT, TENANT_SCOPE_INVALID, EngineError
from .pg_base import PGEntityRepository


class ContentInsightPGRepository(PGEntityRepository):
    model_class = ContentInsightModel
    key_attribute = "insight_uuid"
    type_class = ContentInsightType
    list_type_class = ContentInsightListType
    list_field_name = "content_insight_list"
    entity_name = "content_insight"
    LIST_FILTERS = ("site_uuid",)

    def require(
        self, partition_key: str, insight_uuid: str
    ) -> Any:
        row = self._get_row(partition_key, insight_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"content insight {insight_uuid!r} is not usable in "
                "this tenant partition",
            )
        return row

    # ------------------------------------------------------------------
    # Existence helpers: missing -> CONFLICT, foreign partition ->
    # TENANT_SCOPE_INVALID. The lookup runs without the partition
    # filter so a wrong-partition owner is distinguishable where RLS
    # permits it.
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(session, model, uuid_attribute, value, label):
        row = (
            session.query(model)
            .filter(getattr(model, uuid_attribute) == value)
            .first()
        )
        if row is None:
            raise EngineError(CONFLICT, f"{label} {value!r} does not exist")
        return row

    def require_insight(
        self, session: Session, partition_key: str, insight_uuid: str
    ) -> Any:
        row = self._resolve(
            session, ContentInsightModel, "insight_uuid", insight_uuid,
            "content insight",
        )
        if row.partition_key != partition_key:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"content insight {insight_uuid!r} belongs to another "
                "tenant partition",
            )
        return row

    def require_content_version(
        self, session: Session, partition_key: str, version_uuid: str
    ) -> Any:
        row = self._resolve(
            session, ContentVersionModel, "version_uuid", version_uuid,
            "content version",
        )
        if row.partition_key != partition_key:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"content version {version_uuid!r} belongs to another "
                "tenant partition",
            )
        return row

    def require_evidence(
        self,
        session: Session,
        partition_key: str,
        evidence_type: str,
        evidence_uuid: str,
    ) -> Any:
        if evidence_type == "metrics_snapshot":
            row = self._resolve(
                session, MetricsSnapshotModel, "snapshot_uuid",
                evidence_uuid, "metrics_snapshot",
            )
        elif evidence_type == "geo_observation":
            row = self._resolve(
                session, GEOObservationModel, "observation_uuid",
                evidence_uuid, "geo_observation",
            )
        else:
            raise EngineError(
                CONFLICT,
                f"evidence_type must be one of {list(EVIDENCE_TYPES)}; "
                f"got {evidence_type!r}",
            )
        if row.partition_key != partition_key:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"{evidence_type} {evidence_uuid!r} belongs to another "
                "tenant partition",
            )
        return row

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def create_insight(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        hypothesis: str,
        baseline_window_start,
        baseline_window_end,
        comparison_window_start,
        comparison_window_end,
        baseline_content_version_uuid,
        confounder_notes,
        metrics_snapshot_uuids: list,
        geo_observation_uuids: list,
        actor: dict,
    ) -> Tuple[Any, ...]:
        """Create the insight row and its explicit evidence joins in
        the caller's transaction (the mutation commits once). All
        evidence must resolve before any row is staged, so a failed
        insight stages nothing."""
        joins = [
            ("metrics_snapshot", metrics_snapshot_uuids),
            ("geo_observation", geo_observation_uuids),
        ]
        for evidence_type, uuids in joins:
            for uuid in uuids or []:
                self.require_evidence(
                    session, partition_key, evidence_type, str(uuid)
                )
        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        insight = ContentInsightModel(
            partition_key=partition_key,
            insight_uuid=uuid4().hex,
            site_uuid=site_uuid,
            hypothesis=hypothesis,
            baseline_window_start=baseline_window_start,
            baseline_window_end=baseline_window_end,
            comparison_window_start=comparison_window_start,
            comparison_window_end=comparison_window_end,
            baseline_content_version_uuid=baseline_content_version_uuid,
            confounder_notes=confounder_notes,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(insight)
        for evidence_type, uuids in joins:
            for uuid in uuids or []:
                session.add(
                    InsightEvidenceModel(
                        partition_key=partition_key,
                        insight_uuid=insight.insight_uuid,
                        evidence_type=evidence_type,
                        evidence_uuid=str(uuid),
                    )
                )
        session.commit()
        return insight


__all__ = ["ContentInsightPGRepository"]
