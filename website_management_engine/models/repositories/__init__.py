# -*- coding: utf-8 -*-
"""Per-entity PostgreSQL repositories."""
from .assistant_config_version_repo import AssistantConfigVersionPGRepository
from .assistant_session_repo import AssistantSessionPGRepository
from .lead_handoff_repo import LeadHandoffPGRepository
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
