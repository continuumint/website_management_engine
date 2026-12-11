from .social_account_connection_repo import SocialAccountConnectionRepository
from .social_post_draft_repo import SocialPostDraftRepository
from .social_post_version_repo import SocialPostVersionRepository
from .social_publication_repo import SocialPublicationRepository
# -*- coding: utf-8 -*-
"""Per-entity PostgreSQL repositories."""
from .assistant_config_version_repo import AssistantConfigVersionPGRepository
from .content_insight_repo import ContentInsightPGRepository
from .domain_assignment_repo import DomainAssignmentPGRepository
from .enhancement_proposal_repo import EnhancementProposalPGRepository
from .geo_observation_repo import GEOObservationPGRepository
from .github_repository_repo import GithubRepositoryPGRepository
from .analytics_connection_repo import AnalyticsConnectionPGRepository
from .artifact_repo import ArtifactPGRepository
from .metrics_snapshot_repo import MetricsSnapshotPGRepository
from .translation_policy_repo import TranslationPolicyPGRepository
from .assistant_session_repo import AssistantSessionPGRepository
from .approval_decision_repo import ApprovalDecisionPGRepository
from .content_collection_repo import ContentCollectionPGRepository
from .content_document_repo import ContentDocumentPGRepository
from .content_version_repo import ContentVersionPGRepository
from .decision_request_repo import DecisionRequestPGRepository
from .human_action_repo import HumanActionPGRepository
from .import_batch_repo import ImportBatchPGRepository
from .locale_content_repo import LocaleContentPGRepository
from .media_asset_repo import MediaAssetPGRepository
from .teaser_repo import TeaserPGRepository
from .lead_handoff_repo import LeadHandoffPGRepository
from .deployment_target_repo import DeploymentTargetPGRepository
from .check_run_repo import CheckRunPGRepository
from .deploy_run_repo import DeployRunPGRepository
from .provider_deployment_repo import ProviderDeploymentPGRepository
from .release_manifest_repo import ReleaseManifestPGRepository
from .release_item_repo import ReleaseItemPGRepository
from .webhook_receipt_repo import WebhookReceiptPGRepository
from .marketing_connection_repo import MarketingConnectionPGRepository
from .monitoring_event_repo import MonitoringEventPGRepository
from .operation_attempt_repo import OperationAttemptPGRepository
from .outbox_event_repo import OutboxEventPGRepository
from .site_repo import SitePGRepository
from .state_transition_repo import StateTransitionPGRepository
from .tenant_repo import TenantPGRepository

from .dispatch import clear_registry, get_repo, register_repo

_REPOSITORY_CLASSES = (
    TenantPGRepository,
    SitePGRepository,
    AssistantConfigVersionPGRepository,
    AssistantSessionPGRepository,
    MarketingConnectionPGRepository,
    LeadHandoffPGRepository,
    StateTransitionPGRepository,
    OperationAttemptPGRepository,
    OutboxEventPGRepository,
    MonitoringEventPGRepository,
    ApprovalDecisionPGRepository,
    ContentCollectionPGRepository,
    ContentDocumentPGRepository,
    ContentVersionPGRepository,
    DecisionRequestPGRepository,
    HumanActionPGRepository,
    ImportBatchPGRepository,
    LocaleContentPGRepository,
    MediaAssetPGRepository,
    TeaserPGRepository,
    DeploymentTargetPGRepository,
    ReleaseManifestPGRepository,
    ReleaseItemPGRepository,
    CheckRunPGRepository,
    DeployRunPGRepository,
    ProviderDeploymentPGRepository,
    WebhookReceiptPGRepository,
    TranslationPolicyPGRepository,
    ArtifactPGRepository,
    AnalyticsConnectionPGRepository,
    MetricsSnapshotPGRepository,
    ContentInsightPGRepository,
    DomainAssignmentPGRepository,
    EnhancementProposalPGRepository,
    GEOObservationPGRepository,
    GithubRepositoryPGRepository,
    SocialAccountConnectionRepository,
    SocialPostDraftRepository,
    SocialPostVersionRepository,
    SocialPublicationRepository,
)


def register_all(registry: dict) -> None:
    for repo_class in _REPOSITORY_CLASSES:
        registry[repo_class().entity_type] = repo_class()


__all__ = [
    c.__name__ for c in _REPOSITORY_CLASSES
] + [
    "register_all",
    "get_repo",
    "clear_registry",
    "register_repo",
]
