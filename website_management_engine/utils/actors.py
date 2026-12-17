# -*- coding: utf-8 -*-
"""Actor principal derivation and the day-one role/action matrix (S0-3).

Partition and actor identity always come from the gateway context
(``endpoint_id``, ``part_id``, ``user_id``, ``roles``). No mutation
accepts ``approved_by``, a client-supplied partition, or a role list
(plan §5). Agents and schedulers are structurally denied at human
decision surfaces even when their claims name a human role; visitors
are not principals at all and authorize nothing.

People come with the identity module's claims: a tenant admin holds the
``tenant_admin`` role for the selected tenant and runs every mutation but
``createTenant``; a platform admin (``is_admin`` true) runs every mutation.
The operator keeps the tenant admin's reach.

One authoring surface is owner-configurable: ``putContentDraft`` lets
agents propose by default (plan §6 E-05: agents propose, humans
decide); ``WMS_CONTENT_DRAFT_ACTOR=person-only`` removes agents from
that seat for a deployment.
"""
from __future__ import print_function

__author__ = "bibow"

import os
from typing import Any, Dict, FrozenSet

from .errors import (
    CONFLICT,
    FORBIDDEN,
    STALE_SUBJECT,
    TENANT_SCOPE_INVALID,
    EngineError,
)

# Day-one roles (architecture §8). The pilot allows one person holding
# several roles; the operator is the day-one superset. The tenant admin
# is the identity module's role for a signed-in administrator of the
# selected tenant (identity plan §7).
OPERATOR = "operator"
EDITOR = "editor"
APPROVER = "approver"
TENANT_ADMIN = "tenant_admin"
DAY_ONE_ROLES = (OPERATOR, EDITOR, APPROVER)

# Frozen mutation names.
ALL_MUTATIONS: FrozenSet[str] = frozenset(
    {
        "createTenant",
        "createSite",
        "putAssistantConfigVersion",
        "activateAssistantConfig",
        "createAssistantSession",
        "expireAssistantSession",
        "prepareLeadHandoff",
        "recordLeadHandoffOutcome",
        "reconcileLeadHandoff",
        "putContentDraft",
        "createContentVersion",
        "importShadowContent",
        "requestContentReview",
        "recordContentDecision",
        # E-06 release integrity (migration 0004): freeze is the
        # authoring step; deploy operations are fenced runtime work.
        "freezeReleaseManifest",
        "beginDeployRun",
        "renewDeployLease",
        "completeDeployRun",
        "appendProviderDeployment",
        # E-07 locales/measurement: artifact publication and
        # observation recording are agent runtime work (plan §2/§9);
        # policy and mapping changes stay with people.
        "recordMetricsSnapshot",
        "putTranslationPolicyVersion",
        "putArtifact",
        "createAnalyticsConnection",
        # E-08 improvement/operations (migration 0006): evidence
        # recording and proposal authoring are runtime/authoring
        # work; accepting a proposal is the human decision surface
        # below; provisioning mappings stay with people.
        "recordGEOObservation",
        "createContentInsight",
        "createEnhancementProposal",
        "acceptEnhancementProposal",
        "linkGithubRepository",
        "assignDomain",
        # E-09 social: publishing and observation recording are fenced
        # runtime work; draft authoring is agent/operator work; account
        # binding is a person-only provisioning surface (plan §5/§9).
        "linkSocialAccount",
        "createSocialPostDraft",
        "freezeSocialPostVersion",
        "beginSocialPublication",
        "recordSocialPublicationObservation",
        "reconcileSocialPublication",
    }
)

# E-05 content governance additions.
CONTENT_MUTATIONS: FrozenSet[str] = frozenset(
    {
        "putContentDraft",
        "createContentVersion",
        "importShadowContent",
        "requestContentReview",
        "recordContentDecision",
    }
)

# Where a human decides. Agent/scheduler principals are denied here
# unconditionally (plan §5: even misleading human roles carry no
# authority), regardless of any runtime RBAC toggle.
HUMAN_DECISION_MUTATIONS: FrozenSet[str] = frozenset(
    {
        "putAssistantConfigVersion",
        "activateAssistantConfig",
        # E-05: exact-subject content decisions are a human surface.
        "recordContentDecision",
        # E-08: proposal acceptance is a human decision surface.
        "acceptEnhancementProposal",
        # E-09: binding social accounts is a person-only provisioning
        # decision surface (plan §5/§9).
        "linkSocialAccount",
    }
)

# Service-principal allowlists (runtime operations, not decisions).
AGENT_ALLOWED: FrozenSet[str] = frozenset(
    {
        "createAssistantSession",
        "expireAssistantSession",
        "prepareLeadHandoff",
        "recordLeadHandoffOutcome",
        "reconcileLeadHandoff",
        # Agents propose content; humans decide (plan §5).
        "putContentDraft",
        "importShadowContent",
        "requestContentReview",
        # Fenced deploy workers and provider callbacks (E-06).
        "beginDeployRun",
        "renewDeployLease",
        "completeDeployRun",
        # E-09: agents author social drafts, freeze versions, claim
        # destination publications and record fenced observations;
        # real provider execution stays outside the engine.
        "createSocialPostDraft",
        "freezeSocialPostVersion",
        "beginSocialPublication",
        "recordSocialPublicationObservation",
        "appendProviderDeployment",
        # E-08: agents record evidence, interpret it into insights
        # and propose enhancements; acceptance stays human.
        "recordGEOObservation",
        "createContentInsight",
        "createEnhancementProposal",
    }
)
SCHEDULER_ALLOWED: FrozenSet[str] = frozenset(
    {
        "expireAssistantSession",
        "reconcileLeadHandoff",
        # Lease renewals are scheduler heartbeats (E-06); publication
        # reconciliation is the human/scheduler follow-up (E-OPS-01).
        "renewDeployLease",
        "reconcileSocialPublication",
    }
)

# Only a platform administrator provisions a tenant partition (identity
# plan §6); every other person role fails closed here on that mutation.
PLATFORM_ONLY_MUTATIONS: FrozenSet[str] = frozenset({"createTenant"})

# Person role allowlists. The tenant admin and the operator run every
# mutation but tenant creation; editor authors sites and configuration
# versions; approver activates.
ROLE_ALLOWED: Dict[str, FrozenSet[str]] = {
    TENANT_ADMIN: ALL_MUTATIONS - PLATFORM_ONLY_MUTATIONS,
    OPERATOR: ALL_MUTATIONS - PLATFORM_ONLY_MUTATIONS,
    EDITOR: frozenset(
        {
            "createSite",
            "putAssistantConfigVersion",
            "putContentDraft",
            "createContentVersion",
            "importShadowContent",
            "requestContentReview",
            # Editors author release manifests; humans decide (E-06).
            "freezeReleaseManifest",
            # E-07: editors author locale policy and generated
            # artifacts; policy puts are the authoring step.
            "putTranslationPolicyVersion",
            "putArtifact",
            # E-09: editors author social drafts and freeze versions.
            "createSocialPostDraft",
            "freezeSocialPostVersion",
        }
    ),
    APPROVER: frozenset(
        {
            "activateAssistantConfig",
            "recordContentDecision",
            # E-08: proposal acceptance is the person-approved
            # release into a reviewable draft.
            "acceptEnhancementProposal",
        }
    ),
}

# Owner policy for who may author content drafts through
# putContentDraft. Unset = the plan default (agents propose, humans
# decide). person-only = the owner's strict mode (plan §6 E-05).
DRAFT_ACTOR_POLICY_ENV = "WMS_CONTENT_DRAFT_ACTOR"
AGENT_OR_HUMAN = "agent-or-human"
PERSON_ONLY = "person-only"
DRAFT_ACTOR_POLICIES = (AGENT_OR_HUMAN, PERSON_ONLY)

AGENT_PREFIX = "agent:"
SCHEDULER_PREFIX = "scheduler:"
VISITOR_PREFIX = "visitor:"


def draft_actor_policy() -> str:
    """The owner's putContentDraft actor policy, read per request so a
    changed environment applies to the next call.

    An unrecognized value fails closed to person-only: a typo may take
    agent authority away, never grant it.
    """
    raw = str(os.environ.get(DRAFT_ACTOR_POLICY_ENV) or "").strip().lower()
    if not raw:
        return AGENT_OR_HUMAN
    return raw if raw in DRAFT_ACTOR_POLICIES else PERSON_ONLY


def is_service_principal(principal: Any, roles: Any = None) -> bool:
    """True when the principal is an agent, scheduler, or visitor-like
    non-person account (prefix-based; role claims never override the
    principal kind)."""
    p = str(principal or "")
    return p.startswith(AGENT_PREFIX) or p.startswith(SCHEDULER_PREFIX)


def principal_kind(principal: Any) -> str:
    p = str(principal or "")
    if p.startswith(AGENT_PREFIX):
        return "agent"
    if p.startswith(SCHEDULER_PREFIX):
        return "scheduler"
    if p.startswith(VISITOR_PREFIX):
        return "visitor"
    return "person"


def derive_partition(context: Dict[str, Any]) -> str:
    """Derive ``partition_key`` from verified gateway context only.

    A partition supplied as a mutation argument or in an unverified
    context key is rejected; ``endpoint_id``/``part_id`` must both be
    present (missing = invalid tenant scope, fail closed).
    """
    context = context or {}
    user_supplied = context.get("partition_key")
    endpoint_id = context.get("endpoint_id")
    part_id = context.get("part_id")
    if not user_supplied:
        if not endpoint_id or not part_id:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                "missing gateway endpoint/part identity; the tenant "
                "partition is derived by the gateway, never accepted "
                "from the caller",
            )
        if (
            isinstance(endpoint_id, str)
            and AGENT_PREFIX in endpoint_id
            or isinstance(part_id, str)
            and AGENT_PREFIX in part_id
        ):
            raise EngineError(
                TENANT_SCOPE_INVALID,
                "endpoint/part identity may not embed a service principal",
            )
        return f"{endpoint_id}#{part_id}"

    # The gateway main module derives partition_key from the same
    # endpoint_id/part_id; if both are present it must match, so a
    # poisoned one-liner cannot bypass the derivation.
    if endpoint_id and part_id and user_supplied != f"{endpoint_id}#{part_id}":
        raise EngineError(
            TENANT_SCOPE_INVALID,
            "gateway partition_key does not match endpoint/part identity",
        )
    return str(user_supplied)


def resolve_actor(info: Any) -> Dict[str, Any]:
    """Derive the audited actor from the gateway principal (plan §5).

    There is no caller-supplied actor path: ``updated_by``-style
    arguments do not exist on this engine's mutations. ``on_behalf_of``
    is accepted only from the gateway context (the principal the agent
    run acts for), never from the mutation arguments.
    """
    context = getattr(info, "context", None) or {}
    principal = context.get("user_id")
    if not principal:
        raise EngineError(
            FORBIDDEN,
            "no authenticated principal in context; the gateway must "
            "inject user_id (actor identity is server-derived)",
        )
    kind = principal_kind(principal)
    if kind == "visitor":
        raise EngineError(
            FORBIDDEN,
            "visitor sessions are not principals and authorize no "
            "engine write",
        )
    on_behalf_of = context.get("on_behalf_of")
    return {
        "principal": str(principal),
        "kind": kind,
        "on_behalf_of": on_behalf_of,
        "partition_key": derive_partition(context),
        "roles": [str(r) for r in (context.get("roles") or [])],
        "is_platform_admin": context.get("is_admin") is True,
    }


def authorize(info: Any, mutation: str) -> Dict[str, Any]:
    """Role/action gate for one mutation (S0-3 role/action matrix).

    Returns the resolved actor. Raises ``EngineError`` so the resolver
    can convert it into the structured payload error.
    """
    if mutation not in ALL_MUTATIONS:
        raise EngineError(FORBIDDEN, f"unknown mutation {mutation!r}")
    actor = resolve_actor(info)
    mutation_is_human_decision = mutation in HUMAN_DECISION_MUTATIONS

    if actor["kind"] in ("agent", "scheduler"):
        if mutation_is_human_decision:
            raise EngineError(
                FORBIDDEN,
                f"agent/scheduler principal {actor['principal']!r} may not "
                f"run the human decision mutation {mutation}",
            )
        if mutation == "putContentDraft" and draft_actor_policy() == PERSON_ONLY:
            raise EngineError(
                FORBIDDEN,
                f"agent/scheduler principal {actor['principal']!r} may not "
                f"run {mutation}: {DRAFT_ACTOR_POLICY_ENV}=person-only "
                f"keeps drafting person-only (plan §6 E-05)",
            )
        allowed = AGENT_ALLOWED if actor["kind"] == "agent" else SCHEDULER_ALLOWED
        if mutation not in allowed:
            raise EngineError(
                FORBIDDEN,
                f"{actor['kind']} principal {actor['principal']!r} may not "
                f"run {mutation}",
            )
        return actor

    if actor["is_platform_admin"]:
        return actor
    if mutation in PLATFORM_ONLY_MUTATIONS:
        raise EngineError(
            FORBIDDEN,
            f"{mutation} is a platform administrator operation",
        )

    roles = actor["roles"]
    if not any(role in ROLE_ALLOWED for role in roles):
        raise EngineError(
            FORBIDDEN,
            f"roles {roles or ['(none)']} may not run {mutation}; the "
            f"engine fails closed on missing day-one roles "
            f"({'/'.join(DAY_ONE_ROLES)})",
        )
    allowed_mutations = set().union(
        *(ROLE_ALLOWED[role] for role in roles if role in ROLE_ALLOWED)
    )
    if mutation not in allowed_mutations:
        raise EngineError(
            FORBIDDEN,
            f"roles {roles} may not run {mutation}",
        )
    return actor


def actor_matches(
    actor: Dict[str, Any], owner_principal: Any
) -> bool:
    """Ownership check for bound subjects (sessions, handoffs).

    The subject's recorded owner must be the acting principal, or the
    principal the acting agent run is on behalf of (gateway-verified).
    """
    owner = str(owner_principal or "")
    return owner != "" and owner in (
        actor["principal"],
        str(actor.get("on_behalf_of") or ""),
    )
__all__ = [
    "AGENT_OR_HUMAN",
    "DRAFT_ACTOR_POLICIES",
    "DRAFT_ACTOR_POLICY_ENV",
    "PERSON_ONLY",
    "draft_actor_policy",
    "DAY_ONE_ROLES",
    "CONTENT_MUTATIONS",
    "AGENT_ALLOWED",
    "SCHEDULER_ALLOWED",
    "ROLE_ALLOWED",
    "HUMAN_DECISION_MUTATIONS",
    "PLATFORM_ONLY_MUTATIONS",
    "TENANT_ADMIN",
    "is_service_principal",
    "principal_kind",
    "derive_partition",
    "resolve_actor",
    "authorize",
    "actor_matches",
]
