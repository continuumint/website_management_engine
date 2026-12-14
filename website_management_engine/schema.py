#!/usr/bin/python
# -*- coding: utf-8 -*-
"""GraphQL schema roots for the Website Management Engine.

Mutations and queries implement the frozen phase-0/1 contract
(graphene camelizes the class names to the contract's camelCase
mutation names; e.g. ``CreateTenant`` -> ``createTenant``).
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Any

from graphene import Field, ID, Int, List as GList, ObjectType, ResolveInfo, String

from .mutations.activate_assistant_config import ActivateAssistantConfig
from .mutations.assistant_session import (
    CreateAssistantSession,
    ExpireAssistantSession,
)
from .mutations.create_site import CreateSite
from .mutations.create_tenant import CreateTenant
from .mutations.create_content_version import CreateContentVersion
from .mutations.locales_seo import PutArtifact, PutTranslationPolicyVersion
from .mutations.measurement import (
    CreateAnalyticsConnection,
    RecordMetricsSnapshot,
)
from .mutations.import_shadow_content import ImportShadowContent
from .mutations.lead_handoff import (
    PrepareLeadHandoff,
    ReconcileLeadHandoff,
    RecordLeadHandoffOutcome,
)
from .mutations.record_content_decision import RecordContentDecision
from .mutations.request_content_review import RequestContentReview
from .mutations.improvement import (
    RecordGEOObservation,
    CreateContentInsight,
    CreateEnhancementProposal,
    LinkGithubRepository,
    AssignDomain,
)
from .mutations.accept_enhancement_proposal import AcceptEnhancementProposal
from .mutations.social import (
    BeginSocialPublication,
    CreateSocialPostDraft,
    FreezeSocialPostVersion,
    LinkSocialAccount,
    RecordSocialPublicationObservation,
    ReconcileSocialPublication,
)
from .queries.social import (
    resolve_social_accounts_by_site,
    resolve_social_post_drafts_by_site,
    resolve_social_post_versions_by_draft,
    resolve_social_publications_by_version,
)
from .queries.improvement import (
    resolve_geo_observation_list,
    resolve_content_insight_list,
    resolve_enhancement_proposal_list,
    resolve_github_repository_list,
    resolve_domain_assignment_list,
    resolve_insight_evidence_for_insight,
)
from .types.insight import (
    GEOObservationListType,
    GEOObservationType,
    ContentInsightListType,
    ContentInsightType,
    EnhancementProposalListType,
    EnhancementProposalType,
    GithubRepositoryListType,
    GithubRepositoryType,
    DomainAssignmentListType,
    DomainAssignmentType,
    InsightEvidenceType,
)
from .mutations.put_assistant_config_version import PutAssistantConfigVersion
from .mutations.put_content_draft import PutContentDraft
from .queries.assistant_config_version import (
    resolve_assistant_config_versions_by_site,
)
from .queries.content_document import (
    resolve_content_document,
    resolve_content_document_list,
)
from .queries.content_version import (
    resolve_content_document_versions_by_document,
)
from .queries.decision_request import resolve_decision_request_list
from .queries.locales_seo import (
    resolve_artifact_list,
    resolve_translation_policy_for_site,
)
from .queries.measurement import (
    resolve_analytics_connection_list,
    resolve_metrics_snapshot_list,
)
from .mutations.release import (
    FreezeReleaseManifest,
    BeginDeployRun,
    RenewDeployLease,
    CompleteDeployRun,
    AppendProviderDeployment,
)
from .queries.release import (
    resolve_release_manifest,
    resolve_release_manifest_list,
    resolve_release_items_by_manifest,
    resolve_deploy_runs_by_manifest,
)
from .queries.lead_handoff import (
    resolve_lead_handoff,
    resolve_lead_handoff_list,
)
from .queries.marketing_connection import (
    resolve_marketing_connections_by_site,
)
from .queries.site_readiness import resolve_site_readiness
from .queries.site import resolve_site, resolve_site_list
from .queries.state_transition import resolve_state_transitions_by_subject
from .types.assistant_config_version import (
    AssistantConfigVersionListType,
    AssistantConfigVersionType,
)
from .types.content import (
    ContentDocumentListType,
    ContentDocumentType,
    ContentVersionListType,
    LocaleContentType,
)
from .types.decision_request import (
    DecisionRequestListType,
    DecisionRequestType,
)
from .types.engine_error import EngineErrorType
from .types.site_readiness import SiteReadinessType
from .types.lead_handoff import LeadHandoffListType, LeadHandoffType
from .types.marketing_connection import (
    MarketingConnectionListType,
    MarketingConnectionType,
)
from .types.site import SiteListType, SiteType
from .types.state_transition import StateTransitionListType
from .types.release import (
    ReleaseManifestType,
    ReleaseManifestListType,
    ReleaseItemType,
    ReleaseItemListType,
    DeployRunType,
    DeployRunListType,
    ProviderDeploymentType,
)
from .types.locales_seo import (
    ArtifactListType,
    ArtifactType,
    TranslationPolicyVersionListType,
    TranslationPolicyVersionType,
)
from .types.measurement import (
    AnalyticsConnectionListType,
    AnalyticsConnectionType,
    MetricsSnapshotListType,
    MetricsSnapshotType,
)
from .types.social import (
    SocialAccountConnectionListType,
    SocialAccountConnectionType,
    SocialPostDraftListType,
    SocialPostDraftType,
    SocialPostVersionListType,
    SocialPostVersionType,
    SocialPublicationListType,
    SocialPublicationType,
)


def type_class():
    return [
        SiteType,
        SiteListType,
        AssistantConfigVersionType,
        AssistantConfigVersionListType,
        MarketingConnectionType,
        MarketingConnectionListType,
        LeadHandoffType,
        LeadHandoffListType,
        StateTransitionListType,
        SiteReadinessType,
        EngineErrorType,
        ContentDocumentType,
        ContentDocumentListType,
        LocaleContentType,
        ContentVersionListType,
        DecisionRequestType,
        DecisionRequestListType,
        ReleaseManifestType,
        ReleaseManifestListType,
        ReleaseItemType,
        ReleaseItemListType,
        DeployRunType,
        DeployRunListType,
        ProviderDeploymentType,
        ArtifactType,
        ArtifactListType,
        MetricsSnapshotType,
        MetricsSnapshotListType,
        AnalyticsConnectionType,
        AnalyticsConnectionListType,
        TranslationPolicyVersionType,
        TranslationPolicyVersionListType,
        GEOObservationType,
        GEOObservationListType,
        ContentInsightType,
        ContentInsightListType,
        EnhancementProposalType,
        EnhancementProposalListType,
        GithubRepositoryType,
        GithubRepositoryListType,
        DomainAssignmentType,
        DomainAssignmentListType,
        SocialAccountConnectionType,
        SocialAccountConnectionListType,
        SocialPostDraftType,
        SocialPostDraftListType,
        SocialPostVersionType,
        SocialPostVersionListType,
        SocialPublicationType,
        SocialPublicationListType,
        InsightEvidenceType,
]

class Query(ObjectType):
    ping = String()

    site_readiness = Field(SiteReadinessType, site_id=ID(required=True))
    site = Field(SiteType, site_uuid=String(required=False))
    site_list = Field(
        SiteListType,
        page_number=Int(required=False),
        limit=Int(required=False),
        origin=String(required=False),
        authority_mode=String(required=False),
    )
    assistant_config_versions_by_site = Field(
        AssistantConfigVersionListType,
        site_uuid=String(required=False),
        status=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    marketing_connections_by_site = Field(
        MarketingConnectionListType,
        site_uuid=String(required=False),
        status=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    lead_handoff = Field(LeadHandoffType, handoff_uuid=String(required=False))
    lead_handoff_list = Field(
        LeadHandoffListType,
        recovery_state=String(required=False),
        session_uuid=String(required=False),
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    state_transitions_by_subject = Field(
        StateTransitionListType,
        entity_type=String(required=False),
        entity_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    content_document = Field(
        ContentDocumentType,
        document_uuid=ID(required=True),
    )
    content_document_list = Field(
        ContentDocumentListType,
        site_uuid=String(required=False),
        document_type=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    content_document_versions_by_document = Field(
        ContentVersionListType,
        document_uuid=ID(required=True),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    decision_request_list = Field(
        DecisionRequestListType,
        status=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    release_manifest = Field(ReleaseManifestType, manifest_uuid=ID(required=True))
    release_manifest_list = Field(
        ReleaseManifestListType,
        status=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    release_items_by_manifest = Field(
        ReleaseItemListType,
        manifest_uuid=ID(required=True),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    deploy_runs_by_manifest = Field(
        DeployRunListType,
        manifest_uuid=ID(required=True),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    translation_policy_for_site = Field(
        TranslationPolicyVersionType,
        site_uuid=String(required=True),
    )
    artifact_list = Field(
        ArtifactListType,
        site_uuid=String(required=False),
        kind=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    analytics_connection_list = Field(
        AnalyticsConnectionListType,
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    metrics_snapshot_list = Field(
        MetricsSnapshotListType,
        site_uuid=String(required=False),
        source=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    geo_observation_list = Field(
        GEOObservationListType,
        site_uuid=String(required=False),
        status=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    content_insight_list = Field(
        ContentInsightListType,
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    enhancement_proposal_list = Field(
        EnhancementProposalListType,
        site_uuid=String(required=False),
        status=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    github_repository_list = Field(
        GithubRepositoryListType,
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    domain_assignment_list = Field(
        DomainAssignmentListType,
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    insight_evidence_for_insight = Field(
        GList(InsightEvidenceType),
        insight_uuid=ID(required=True),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    social_post_drafts_by_site = Field(
        SocialPostDraftListType,
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    social_post_versions_by_draft = Field(
        SocialPostVersionListType,
        draft_uuid=ID(required=True),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    social_publications_by_version = Field(
        SocialPublicationListType,
        version_uuid=ID(required=True),
        page_number=Int(required=False),
        limit=Int(required=False),
    )
    social_accounts_by_site = Field(
        SocialAccountConnectionListType,
        site_uuid=String(required=False),
        page_number=Int(required=False),
        limit=Int(required=False),
    )

    def resolve_ping(self, info: ResolveInfo) -> str:
        return "pong"

    def resolve_site(self, info: ResolveInfo, **kwargs: Any):
        return resolve_site(info, **kwargs)

    def resolve_site_readiness(self, info: ResolveInfo, **kwargs: Any):
        return resolve_site_readiness(info, **kwargs)

    def resolve_site_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_site_list(info, **kwargs)


    def resolve_assistant_config_versions_by_site(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_assistant_config_versions_by_site(info, **kwargs)

    def resolve_marketing_connections_by_site(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_marketing_connections_by_site(info, **kwargs)

    def resolve_lead_handoff(self, info: ResolveInfo, **kwargs: Any):
        return resolve_lead_handoff(info, **kwargs)

    def resolve_lead_handoff_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_lead_handoff_list(info, **kwargs)

    def resolve_state_transitions_by_subject(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_state_transitions_by_subject(info, **kwargs)

    def resolve_content_document(self, info: ResolveInfo, **kwargs: Any):
        return resolve_content_document(info, **kwargs)

    def resolve_content_document_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_content_document_list(info, **kwargs)

    def resolve_content_document_versions_by_document(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_content_document_versions_by_document(info, **kwargs)

    def resolve_decision_request_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_decision_request_list(info, **kwargs)

    def resolve_release_manifest(self, info: ResolveInfo, **kwargs: Any):
        return resolve_release_manifest(info, **kwargs)

    def resolve_release_manifest_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_release_manifest_list(info, **kwargs)

    def resolve_release_items_by_manifest(self, info: ResolveInfo, **kwargs: Any):
        return resolve_release_items_by_manifest(info, **kwargs)

    def resolve_deploy_runs_by_manifest(self, info: ResolveInfo, **kwargs: Any):
        return resolve_deploy_runs_by_manifest(info, **kwargs)
    def resolve_translation_policy_for_site(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_translation_policy_for_site(info, **kwargs)

    def resolve_artifact_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_artifact_list(info, **kwargs)

    def resolve_analytics_connection_list(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_analytics_connection_list(info, **kwargs)

    def resolve_geo_observation_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_geo_observation_list(info, **kwargs)

    def resolve_content_insight_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_content_insight_list(info, **kwargs)

    def resolve_enhancement_proposal_list(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_enhancement_proposal_list(info, **kwargs)

    def resolve_github_repository_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_github_repository_list(info, **kwargs)

    def resolve_domain_assignment_list(self, info: ResolveInfo, **kwargs: Any):
        return resolve_domain_assignment_list(info, **kwargs)

    def resolve_insight_evidence_for_insight(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_insight_evidence_for_insight(info, **kwargs)

    def resolve_metrics_snapshot_list(
        self, info: ResolveInfo, **kwargs: Any
    ):
        return resolve_metrics_snapshot_list(info, **kwargs)

    def resolve_social_post_drafts_by_site(self, info: ResolveInfo, **kwargs: Any):
        return resolve_social_post_drafts_by_site(info, **kwargs)
    def resolve_social_post_versions_by_draft(self, info: ResolveInfo, **kwargs: Any):
        return resolve_social_post_versions_by_draft(info, **kwargs)
    def resolve_social_publications_by_version(self, info: ResolveInfo, **kwargs: Any):
        return resolve_social_publications_by_version(info, **kwargs)
    def resolve_social_accounts_by_site(self, info: ResolveInfo, **kwargs: Any):
        return resolve_social_accounts_by_site(info, **kwargs)


class Mutations(ObjectType):
    create_tenant = CreateTenant.Field()
    create_site = CreateSite.Field()
    put_assistant_config_version = PutAssistantConfigVersion.Field()
    activate_assistant_config = ActivateAssistantConfig.Field()
    create_assistant_session = CreateAssistantSession.Field()
    expire_assistant_session = ExpireAssistantSession.Field()
    prepare_lead_handoff = PrepareLeadHandoff.Field()
    record_lead_handoff_outcome = RecordLeadHandoffOutcome.Field()
    reconcile_lead_handoff = ReconcileLeadHandoff.Field()
    put_content_draft = PutContentDraft.Field()
    create_content_version = CreateContentVersion.Field()
    import_shadow_content = ImportShadowContent.Field()
    request_content_review = RequestContentReview.Field()
    record_content_decision = RecordContentDecision.Field()
    freeze_release_manifest = FreezeReleaseManifest.Field()
    begin_deploy_run = BeginDeployRun.Field()
    renew_deploy_lease = RenewDeployLease.Field()
    complete_deploy_run = CompleteDeployRun.Field()
    append_provider_deployment = AppendProviderDeployment.Field()
    put_translation_policy_version = PutTranslationPolicyVersion.Field()
    put_artifact = PutArtifact.Field()
    create_analytics_connection = CreateAnalyticsConnection.Field()
    record_metrics_snapshot = RecordMetricsSnapshot.Field()
    record_geo_observation = RecordGEOObservation.Field()
    create_content_insight = CreateContentInsight.Field()
    create_enhancement_proposal = CreateEnhancementProposal.Field()
    accept_enhancement_proposal = AcceptEnhancementProposal.Field()
    link_github_repository = LinkGithubRepository.Field()
    assign_domain = AssignDomain.Field()
    link_social_account = LinkSocialAccount.Field()
    create_social_post_draft = CreateSocialPostDraft.Field()
    freeze_social_post_version = FreezeSocialPostVersion.Field()
    begin_social_publication = BeginSocialPublication.Field()
    record_social_publication_observation = RecordSocialPublicationObservation.Field()
    reconcile_social_publication = ReconcileSocialPublication.Field()



__all__ = ["Query", "Mutations", "type_class"]
