#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Gateway deployment hook and dispatch for the ``wme`` service (S0-1).

Class ``WebsiteManagementEngine``, method ``website_management_graphql``,
authenticated POST dispatch through ``silvaengine_gateway`` (plan §3).
The gateway injects ``endpoint_id``/``part_id``/``user_id``/``roles``
into the resolver context; the partition is derived here, never taken
from client arguments (plan §5)."""
from __future__ import print_function

__author__ = "bibow"

import logging
from typing import Any, Dict, List

from graphene import Schema

from silvaengine_utility import Graphql

from .handlers.config import Config
from .schema import Mutations, Query, type_class

QUERY_ACTIONS = (
    {"action": "ping", "label": "Ping"},
    {"action": "site", "label": "View Site"},
    {"action": "siteList", "label": "View Site List"},
    {"action": "assistantConfigVersionsBySite", "label": "View Assistant Config Versions"},
    {"action": "marketingConnectionsBySite", "label": "View Marketing Connections"},
    {"action": "leadHandoff", "label": "View Lead Handoff"},
    {"action": "leadHandoffList", "label": "View Lead Handoff List"},
    {"action": "stateTransitionsBySubject", "label": "View State Transitions"},
    {"action": "siteReadiness", "label": "View Site Readiness"},
    {"action": "contentDocument", "label": "View Content Document"},
    {"action": "contentDocumentList", "label": "View Content Document List"},
    {"action": "contentDocumentVersionsByDocument", "label": "View Content Versions"},
    {"action": "decisionRequestList", "label": "View Decision Requests"},
    {"action": "insightEvidenceForInsight", "label": "View Insight Evidence"},
)

MUTATION_ACTIONS = (
    {"action": "createTenant", "label": "Create Tenant"},
    {"action": "createSite", "label": "Create Site"},
    {"action": "putAssistantConfigVersion", "label": "Put Assistant Config Version"},
    {"action": "activateAssistantConfig", "label": "Activate Assistant Config"},
    {"action": "createAssistantSession", "label": "Create Assistant Session"},
    {"action": "expireAssistantSession", "label": "Expire Assistant Session"},
    {"action": "prepareLeadHandoff", "label": "Prepare Lead Handoff"},
    {"action": "recordLeadHandoffOutcome", "label": "Record Lead Handoff Outcome"},
    {"action": "reconcileLeadHandoff", "label": "Reconcile Lead Handoff"},
    {"action": "putContentDraft", "label": "Put Content Draft"},
    {"action": "createContentVersion", "label": "Create Content Version"},
    {"action": "importShadowContent", "label": "Import Shadow Content"},
    {"action": "requestContentReview", "label": "Request Content Review"},
    {"action": "recordContentDecision", "label": "Record Content Decision"},
)


def deploy() -> List[Dict[str, Any]]:
    """Service manifest for the gateway deployment."""
    return [
        {
            "service": "Website Management",
            "class": "WebsiteManagementEngine",
            "functions": {
                "website_management_graphql": {
                    "is_static": False,
                    "label": "Website Management GraphQL",
                    "query": list(QUERY_ACTIONS),
                    "mutation": list(MUTATION_ACTIONS),
                    "type": "RequestResponse",
                    "support_methods": ["POST"],
                    "is_auth_required": True,
                    "is_graphql": True,
                    "disabled_in_resources": True,
                },
            },
        }
    ]


class WebsiteManagementEngine(Graphql):
    def __init__(self, logger: logging.Logger, **setting: Dict[str, Any]) -> None:
        Graphql.__init__(self, logger, **setting)
        Config.initialize(logger, setting)
        self.logger = logger
        self.setting = dict(Config.get_setting())

    def _apply_partition_defaults(self, params: Dict[str, Any]) -> None:
        """Derive the tenant partition from gateway context (plan §5).

        Rejects requests whose endpoint/part identity is missing instead
        of accepting a client-supplied partition.
        """
        endpoint_id = params.get("endpoint_id", self.setting.get("endpoint_id"))
        part_id = params.get("metadata", {}).get(
            "part_id", params.get("part_id", self.setting.get("part_id"))
        )
        if not endpoint_id or not part_id:
            self.logger.error(
                "Missing endpoint_id or part_id: endpoint_id=%s", endpoint_id
            )
            raise ValueError(
                "Both 'endpoint_id' and 'part_id' are required to derive "
                "the tenant partition."
            )
        if params.get("context") is None:
            params["context"] = {}
        context = params["context"]
        context.setdefault("endpoint_id", endpoint_id)
        context.setdefault("part_id", part_id)
        context.setdefault("partition_key", f"{endpoint_id}#{part_id}")

    def website_management_graphql(self, **params: Dict[str, Any]) -> Any:
        self._apply_partition_defaults(params)
        partition_key = params["context"]["partition_key"]
        if Config.DB_BACKEND == "postgresql":
            Config._set_rls_context(partition_key)
        return self.execute(self.build_graphql_schema(), **params)

    @staticmethod
    def build_graphql_schema() -> Schema:
        """Schema used by dispatch and by the contract snapshot export."""
        return Schema(
            query=Query,
            mutation=Mutations,
            types=type_class(),
        )


def dispatch_graphql(**params: Any) -> Any:
    """Gateway dispatch function (route manifest entry point).

    Rolls back a failed request and always removes the scoped session
    so pooled connections never leak tenant context between requests.
    """
    logger = Config.get_logger()
    instance = WebsiteManagementEngine(logger, **Config.get_setting())
    db_session = Config.db_session
    try:
        return instance.website_management_graphql(**params)
    except Exception:
        if db_session is not None:
            db_session.rollback()
        raise
    finally:
        if db_session is not None:
            db_session.remove()


__all__ = ["WebsiteManagementEngine", "deploy", "dispatch_graphql"]
