# -*- coding: utf-8 -*-
"""E-08 improvement/operations reads (frozen contract): GEO
observation, content insight, enhancement proposal, github repository
and domain assignment lists, plus the v0.8 insight-evidence join
read. All reads run inside the caller's RLS tenant scope and return
exactly what was recorded."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict, List

from ..handlers.config import Config
from ..models.postgresql import InsightEvidenceModel
from ..models.repositories import get_repo
from ..types.insight import InsightEvidenceType


def resolve_geo_observation_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("geo_observation").list(info, **kwargs)


def resolve_content_insight_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("content_insight").list(info, **kwargs)


def resolve_enhancement_proposal_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("enhancement_proposal").list(info, **kwargs)


def resolve_github_repository_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("github_repository").list(info, **kwargs)


def resolve_domain_assignment_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("domain_assignment").list(info, **kwargs)


def resolve_insight_evidence_for_insight(
    info: Any, insight_uuid: str
) -> List[InsightEvidenceType]:
    """Return the evidence join rows recorded for one content insight.

    Runs inside the caller's RLS tenant scope (the partition_key is
    taken from the gateway-injected context, never from the client);
    a foreign-partition ``insightUuid`` returns ``[]`` because the RLS
    policy on ``wme_insight_evidence`` hides rows outside the active
    partition. Returns the join rows exactly as recorded: the row's
    ``evidence_type`` ("metrics_snapshot" or "geo_observation") and the
    referenced ``evidence_uuid``. No pagination is applied here: the
    E-08 plan caps evidence cardinality per insight to a small set
    and the resolver never aggregates across rows. The optional
    ``page_number`` / ``limit`` arguments are accepted on the Query
    field for forward compatibility and intentionally ignored.
    """
    partition_key = info.context.get("partition_key")
    rows = (
        Config.db_session.query(InsightEvidenceModel)
        .filter(
            InsightEvidenceModel.partition_key == partition_key,
            InsightEvidenceModel.insight_uuid == insight_uuid,
        )
        .order_by(
            InsightEvidenceModel.evidence_type.asc(),
            InsightEvidenceModel.evidence_uuid.asc(),
        )
        .all()
    )
    return [
        InsightEvidenceType(
            partition_key=row.partition_key,
            insight_uuid=row.insight_uuid,
            evidence_type=row.evidence_type,
            evidence_uuid=row.evidence_uuid,
        )
        for row in rows
    ]


__all__ = [
    "resolve_geo_observation_list",
    "resolve_content_insight_list",
    "resolve_enhancement_proposal_list",
    "resolve_github_repository_list",
    "resolve_domain_assignment_list",
    "resolve_insight_evidence_for_insight",
]
