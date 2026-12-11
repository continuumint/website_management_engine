# -*- coding: utf-8 -*-
"""E-08 improvement/operations mutations (plan §4, §8):

recordGEOObservation — GEO citation evidence. The reported status is
persisted exactly (cited | not-observed | unavailable | not-checked);
unavailability is never converted into a visibility score or a zero
(E-ANA-01); citation_refs record optional provenance; the identical
observation replays.

createContentInsight — interpretation over referenced evidence. Every
evidence uuid must exist in the same partition (missing -> CONFLICT,
foreign partition -> TENANT_SCOPE_INVALID); windows and confounder
notes are stored verbatim and no causal-improvement field exists.

createEnhancementProposal — a draft proposal bound to the exact
insight and baseline version; status stays ``proposed``.

linkGithubRepository / assignDomain — authorized mapping records
only: no production, provisioning or provider action of any kind.
"""
from __future__ import print_function

import datetime
from typing import Any, Optional

from graphene import (
    Boolean,
    DateTime,
    Field,
    Int,
    JSONString,
    List as GList,
    Mutation,
    String,
)
from .measurement import _parse_window
from ..models.repositories import get_repo
from ..types.insight import (
    ContentInsightType,
    DomainAssignmentType,
    EnhancementProposalType,
    GEOObservationType,
    GithubRepositoryType,
)
from ..handlers.config import Config
from ..utils.errors import CONFLICT, EngineError
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.rls import set_rls_context
from .common import error_payload


def _validate_window_pair(start, end, label_start: str, label_end: str):
    if start and end and start > end:
        raise EngineError(
            CONFLICT, f"{label_start} must not be after {label_end}"
        )


class RecordGEOObservation(Mutation):
    geo_observation = Field(GEOObservationType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        query_cohort = String(required=True)
        locale = String(required=False)
        surface = String(required=False)
        status = String(required=True)
        observed_at = DateTime(required=False)
        citation_refs = GList(String, required=True)
        evidence_notes = JSONString(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RecordGEOObservation":
        try:
            actor = authorize(info, "recordGEOObservation")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            row, created = get_repo("geo_observation").record_observation(
                session,
                partition_key=partition,
                site_uuid=str(kwargs["site_uuid"]),
                query_cohort=str(kwargs["query_cohort"]).strip(),
                locale=kwargs.get("locale"),
                surface=kwargs.get("surface"),
                status=str(kwargs["status"]),
                observed_at=_parse_window(
                    kwargs.get("observed_at"), "observed_at"
                ),
                citation_refs=[
                    str(ref).strip()
                    for ref in (kwargs["citation_refs"] or [])
                    if str(ref).strip()
                ],
                evidence_notes=kwargs.get("evidence_notes"),
                actor=actor,
            )
            return RecordGEOObservation(
                geo_observation=get_repo("geo_observation").get_type(
                    info, row
                ),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RecordGEOObservation(error=error_payload(exc))


class CreateContentInsight(Mutation):
    content_insight = Field(ContentInsightType)
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        hypothesis = String(required=True)
        baseline_window_start = DateTime(required=False)
        baseline_window_end = DateTime(required=False)
        comparison_window_start = DateTime(required=False)
        comparison_window_end = DateTime(required=False)
        metrics_snapshot_uuids = GList(String, required=True)
        geo_observation_uuids = GList(String, required=True)
        baseline_content_version_uuid = String(required=False)
        confounder_notes = JSONString(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateContentInsight":
        try:
            actor = authorize(info, "createContentInsight")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            hypothesis = str(kwargs["hypothesis"]).strip()
            if not hypothesis:
                raise EngineError(
                    CONFLICT, "hypothesis must be non-empty"
                )
            baseline_start = _parse_window(
                kwargs.get("baseline_window_start"), "baseline_window_start"
            )
            baseline_end = _parse_window(
                kwargs.get("baseline_window_end"), "baseline_window_end"
            )
            comparison_start = _parse_window(
                kwargs.get("comparison_window_start"),
                "comparison_window_start",
            )
            comparison_end = _parse_window(
                kwargs.get("comparison_window_end"),
                "comparison_window_end",
            )
            _validate_window_pair(
                baseline_start, baseline_end,
                "baseline_window_start", "baseline_window_end",
            )
            _validate_window_pair(
                comparison_start, comparison_end,
                "comparison_window_start", "comparison_window_end",
            )
            metrics_uuids = [
                str(u).strip()
                for u in (kwargs["metrics_snapshot_uuids"] or [])
                if str(u).strip()
            ]
            geo_uuids = [
                str(u).strip()
                for u in (kwargs["geo_observation_uuids"] or [])
                if str(u).strip()
            ]
            row = get_repo("content_insight").create_insight(
                session,
                partition_key=partition,
                site_uuid=str(kwargs["site_uuid"]),
                hypothesis=hypothesis,
                baseline_window_start=baseline_start,
                baseline_window_end=baseline_end,
                comparison_window_start=comparison_start,
                comparison_window_end=comparison_end,
                baseline_content_version_uuid=kwargs.get(
                    "baseline_content_version_uuid"
                ),
                confounder_notes=kwargs.get("confounder_notes"),
                metrics_snapshot_uuids=metrics_uuids,
                geo_observation_uuids=geo_uuids,
                actor=actor,
            )
            return CreateContentInsight(
                content_insight=get_repo("content_insight").get_type(
                    info, row
                ),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateContentInsight(error=error_payload(exc))


class CreateEnhancementProposal(Mutation):
    enhancement_proposal = Field(EnhancementProposalType)
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        insight_uuid = String(required=True)
        baseline_content_version_uuid = String(required=True)
        target_content_version_uuid = String(required=False)
        proposed_text = String(required=True)
        limitations = JSONString(required=False)

    @staticmethod
    def mutate(
        root: Any, info: Any, **kwargs: Any
    ) -> "CreateEnhancementProposal":
        try:
            actor = authorize(info, "createEnhancementProposal")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            insight_repo = get_repo("content_insight")
            insight_repo.require_insight(
                session, partition, str(kwargs["insight_uuid"])
            )
            insight_repo.require_content_version(
                session, partition,
                str(kwargs["baseline_content_version_uuid"]),
            )
            target = kwargs.get("target_content_version_uuid")
            if target:
                insight_repo.require_content_version(
                    session, partition, str(target)
                )
            proposed_text = str(kwargs["proposed_text"]).strip()
            if not proposed_text:
                raise EngineError(
                    CONFLICT, "proposed_text must be non-empty"
                )
            row = get_repo("enhancement_proposal").create_proposal(
                session,
                partition_key=partition,
                site_uuid=str(kwargs["site_uuid"]),
                insight_uuid=str(kwargs["insight_uuid"]),
                baseline_content_version_uuid=str(
                    kwargs["baseline_content_version_uuid"]
                ),
                target_content_version_uuid=(
                    str(target).strip() if target else None
                ),
                proposed_text=proposed_text,
                limitations=kwargs.get("limitations"),
                actor=actor,
            )
            return CreateEnhancementProposal(
                enhancement_proposal=get_repo(
                    "enhancement_proposal"
                ).get_type(info, row),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateEnhancementProposal(error=error_payload(exc))


class LinkGithubRepository(Mutation):
    github_repository = Field(GithubRepositoryType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        repo_owner = String(required=True)
        repo_name = String(required=True)
        mapping_notes = JSONString(required=False)
        duplicate_window_hours = Int(required=False)

    @staticmethod
    def mutate(
        root: Any, info: Any, **kwargs: Any
    ) -> "LinkGithubRepository":
        try:
            actor = authorize(info, "linkGithubRepository")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            row, created = get_repo(
                "github_repository"
            ).link_repository(
                session,
                partition_key=partition,
                site_uuid=str(kwargs["site_uuid"]),
                repo_owner=kwargs["repo_owner"],
                repo_name=kwargs["repo_name"],
                mapping_notes=kwargs.get("mapping_notes"),
                duplicate_window_hours=kwargs.get(
                    "duplicate_window_hours"
                ),
                actor=actor,
            )
            return LinkGithubRepository(
                github_repository=get_repo("github_repository").get_type(
                    info, row
                ),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return LinkGithubRepository(error=error_payload(exc))


class AssignDomain(Mutation):
    domain_assignment = Field(DomainAssignmentType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        domain = String(required=True)
        provider = String(required=True)
        mapping_notes = JSONString(required=False)
        duplicate_window_hours = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "AssignDomain":
        try:
            actor = authorize(info, "assignDomain")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            row, created = get_repo("domain_assignment").assign_domain(
                session,
                partition_key=partition,
                site_uuid=str(kwargs["site_uuid"]),
                domain=kwargs["domain"],
                provider=kwargs["provider"],
                mapping_notes=kwargs.get("mapping_notes"),
                duplicate_window_hours=kwargs.get(
                    "duplicate_window_hours"
                ),
                actor=actor,
            )
            return AssignDomain(
                domain_assignment=get_repo("domain_assignment").get_type(
                    info, row
                ),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return AssignDomain(error=error_payload(exc))


__all__ = [
    "RecordGEOObservation",
    "CreateContentInsight",
    "CreateEnhancementProposal",
    "LinkGithubRepository",
    "AssignDomain",
]
