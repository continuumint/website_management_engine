# -*- coding: utf-8 -*-
"""GraphQL surface types for E-08 improvement/operations (plan §4):
GEO observation evidence, insights over evidence, draft enhancement
proposals, and authorized provisioning mappings. Evidence and insight
records surface exactly what was recorded; proposals surface their
draft status only.
"""
from __future__ import print_function

__author__ = "bibow"

from graphene import Boolean, DateTime, Int, JSONString, List, ObjectType, String

from silvaengine_dynamodb_base import ListObjectType

class GEOObservationType(ObjectType):
    observation_hash = String()
    partition_key = String()
    observation_uuid = String()
    site_uuid = String()
    query_cohort = String()
    locale = String()
    surface = String()
    status = String()
    observed_at = DateTime()
    citation_refs = List(String)
    evidence_notes = JSONString()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class GEOObservationListType(ListObjectType):
    geo_observation_list = List(GEOObservationType)


class ContentInsightType(ObjectType):
    partition_key = String()
    insight_uuid = String()
    site_uuid = String()
    hypothesis = String()
    baseline_window_start = DateTime()
    baseline_window_end = DateTime()
    comparison_window_start = DateTime()
    comparison_window_end = DateTime()
    baseline_content_version_uuid = String()
    confounder_notes = JSONString()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ContentInsightListType(ListObjectType):
    content_insight_list = List(ContentInsightType)


class EnhancementProposalType(ObjectType):
    partition_key = String()
    proposal_uuid = String()
    site_uuid = String()
    insight_uuid = String()
    baseline_content_version_uuid = String()
    target_content_version_uuid = String()
    proposed_text = String()
    limitations = JSONString()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class EnhancementProposalListType(ListObjectType):
    enhancement_proposal_list = List(EnhancementProposalType)


class GithubRepositoryType(ObjectType):
    partition_key = String()
    repository_uuid = String()
    site_uuid = String()
    repo_owner = String()
    repo_name = String()
    mapping_notes = JSONString()
    duplicate_window_hours = Int()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class GithubRepositoryListType(ListObjectType):
    github_repository_list = List(GithubRepositoryType)


class DomainAssignmentType(ObjectType):
    partition_key = String()
    assignment_uuid = String()
    site_uuid = String()
    domain = String()
    provider = String()
    mapping_notes = JSONString()
    duplicate_window_hours = Int()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class DomainAssignmentListType(ListObjectType):
    domain_assignment_list = List(DomainAssignmentType)


class InsightEvidenceType(ObjectType):
    """Insight evidence join row (E-08, phase 7, read surface v0.8).

    The join table carries the multi-source evidence support recorded
    at ``createContentInsight`` time: every insight is supported by
    many MetricsSnapshot rows AND many GEOObservation rows (the single
    FK cannot span two parents, so the explicit join stores the
    ``evidence_type`` and the referenced uuid verbatim). The resolver
    runs through the standard tenant-scoped session; RLS on
    ``wme_insight_evidence`` (installed in migration 0006) ensures a
    foreign-partition ``insightUuid`` returns no rows.
    """

    partition_key = String()
    insight_uuid = String()
    evidence_type = String()
    evidence_uuid = String()


__all__ = [
    "GEOObservationType",
    "GEOObservationListType",
    "ContentInsightType",
    "ContentInsightListType",
    "EnhancementProposalType",
    "EnhancementProposalListType",
    "GithubRepositoryType",
    "GithubRepositoryListType",
    "DomainAssignmentType",
    "DomainAssignmentListType",
    "InsightEvidenceType",
]
