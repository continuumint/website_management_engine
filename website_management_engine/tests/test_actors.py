# -*- coding: utf-8 -*-
"""S0-3: actor derivation, role/action matrix, forged-actor rejection.

Pure-logic tests: no database is touched, so no RLS claim is possible
or made."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from website_management_engine.utils.actors import (
    ALL_MUTATIONS,
    PLATFORM_ONLY_MUTATIONS,
    authorize,
    derive_partition,
    draft_actor_policy,
    is_service_principal,
    principal_kind,
)
from website_management_engine.utils.errors import (
    EngineError,
    exit_code_for,
    EXIT_PENDING_RECONCILIATION,
    EXIT_SUCCESS,
    PENDING_RECONCILIATION,
)


def info(ctx):
    return SimpleNamespace(context=ctx)


PART = {"endpoint_id": "ep1", "part_id": "part1"}
OPERATOR = {**PART, "user_id": "op#1", "roles": ["operator"]}
AGENT = {**PART, "user_id": "agent:r1", "roles": ["agent"]}
SCHEDULER = {**PART, "user_id": "scheduler:s1", "roles": ["scheduler"]}
VISITOR = {**PART, "user_id": "visitor:v1", "roles": []}
FORGED = {**PART, "user_id": "op#1", "roles": ["approver"]}
TENANT_ADMIN = {**PART, "user_id": "ta#1", "roles": ["tenant_admin"]}
PLATFORM_ADMIN = {**OPERATOR, "is_admin": True}


def test_agent_principal_denied_at_human_decision_surfaces():
    for mutation in ("putAssistantConfigVersion", "activateAssistantConfig"):
        with pytest.raises(EngineError) as exc:
            authorize(info(AGENT), mutation)
        assert exc.value.code == "FORBIDDEN"
        exc2 = None
    assert exc2 is None


def test_agent_misleading_human_role_still_denied():
    poison = {**AGENT, "roles": ["operator", "approver"]}
    with pytest.raises(EngineError) as exc:
        authorize(info(poison), "activateAssistantConfig")
    assert exc.value.code == "FORBIDDEN"


def test_agent_allowed_on_service_surfaces_only():
    actor = authorize(info(AGENT), "prepareLeadHandoff")
    assert actor["principal"] == "agent:r1"
    with pytest.raises(EngineError) as exc:
        authorize(info(AGENT), "createTenant")
    assert exc.value.code == "FORBIDDEN"


def test_scheduler_allowlist():
    authorize(info(SCHEDULER), "reconcileLeadHandoff")
    with pytest.raises(EngineError) as exc:
        authorize(info(SCHEDULER), "prepareLeadHandoff")
    assert exc.value.code == "FORBIDDEN"


def test_visitor_principal_authorizes_nothing():
    with pytest.raises(EngineError) as exc:
        authorize(info(VISITOR), "prepareLeadHandoff")
    assert exc.value.code == "FORBIDDEN"


def test_missing_principal_fails_closed():
    with pytest.raises(EngineError) as exc:
        authorize(info({**PART}), "createSite")
    assert exc.value.code == "FORBIDDEN"


def test_missing_partition_is_scope_invalid():
    with pytest.raises(EngineError) as exc:
        authorize(info({"user_id": "op#1", "roles": ["operator"]}), "createSite")
    assert exc.value.code == "TENANT_SCOPE_INVALID"


def test_mismatched_partition_rejected():
    poison = {**OPERATOR, "partition_key": "attacker#part"}
    with pytest.raises(EngineError) as exc:
        derive_partition(poison)
    assert exc.value.code == "TENANT_SCOPE_INVALID"


def test_partition_derived_from_endpoint_and_part():
    assert derive_partition(dict(PART)) == "ep1#part1"


def test_derived_partition_used_for_actor():
    actor = authorize(info(PLATFORM_ADMIN), "createTenant")
    assert actor["partition_key"] == "ep1#part1"


def test_tenant_admin_runs_every_mutation_but_create_tenant():
    for mutation in ALL_MUTATIONS - PLATFORM_ONLY_MUTATIONS:
        assert authorize(info(TENANT_ADMIN), mutation)["principal"] == "ta#1"
    for principal in (TENANT_ADMIN, OPERATOR):
        with pytest.raises(EngineError) as exc:
            authorize(info(principal), "createTenant")
        assert exc.value.code == "FORBIDDEN"
        assert exc.value.message == "createTenant is a platform administrator operation"
    assert authorize(info(OPERATOR), "createSite")["principal"] == "op#1"


def test_platform_admin_runs_every_mutation():
    for mutation in ALL_MUTATIONS:
        assert authorize(info(PLATFORM_ADMIN), mutation)["is_platform_admin"] is True
    roleless_admin = {**PART, "user_id": "root#1", "roles": [], "is_admin": True}
    assert authorize(info(roleless_admin), "createTenant")["principal"] == "root#1"
    assert authorize(info(OPERATOR), "createSite")["is_platform_admin"] is False
    string_flag = {**PLATFORM_ADMIN, "is_admin": "true"}
    with pytest.raises(EngineError) as exc:
        authorize(info(string_flag), "createTenant")
    assert exc.value.code == "FORBIDDEN"


def test_role_matrix_missing_roles_fail_closed():
    none_roles = {**OPERATOR, "roles": []}
    with pytest.raises(EngineError) as exc:
        authorize(info(none_roles), "expireAssistantSession")
    assert exc.value.code == "FORBIDDEN"


def test_editor_and_approver_surfaces():
    editor = {**PART, "user_id": "ed#1", "roles": ["editor"]}
    approver = {**PART, "user_id": "ap#1", "roles": ["approver"]}
    with pytest.raises(EngineError) as exc:
        authorize(info(editor), "activateAssistantConfig")
    assert exc.value.code == "FORBIDDEN"
    with pytest.raises(EngineError) as exc2:
        authorize(info(approver), "putAssistantConfigVersion")
    assert exc2.value.code == "FORBIDDEN"
    assert authorize(info(editor), "putAssistantConfigVersion")["principal"]
    # A person may also run service surfaces the operator owns.
    assert authorize(info({**OPERATOR}), "reconcileLeadHandoff")["principal"]


def test_service_principal_detection_prefix_only():
    assert is_service_principal("agent:x")
    assert is_service_principal("scheduler:x")
    assert not is_service_principal("op1", ["agent"])  # roles lie


def test_principal_kinds():
    assert principal_kind("agent:x") == "agent"
    assert principal_kind("scheduler:x") == "scheduler"
    assert principal_kind("visitor:x") == "visitor"
    assert principal_kind("op:x") == "person"


def test_frozen_mutation_names_complete():
    assert ALL_MUTATIONS == frozenset(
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
            # E-05 content governance (additive to the frozen surface).
            "putContentDraft",
            "createContentVersion",
            "importShadowContent",
            "requestContentReview",
            "recordContentDecision",
            # E-06 release integrity (additive to the frozen surface).
            "freezeReleaseManifest",
            "beginDeployRun",
            "renewDeployLease",
            "completeDeployRun",
            "appendProviderDeployment",
            # E-07 locales/measurement (additive to the frozen surface).
            "putTranslationPolicyVersion",
            "putArtifact",
            "createAnalyticsConnection",
            "recordMetricsSnapshot",
            # E-08 improvement/operations (additive to the frozen
            # surface; acceptance is the human decision surface).
            "recordGEOObservation",
            "createContentInsight",
            "createEnhancementProposal",
            "acceptEnhancementProposal",
            "linkGithubRepository",
            "assignDomain",
            # E-09 social publications (additive; account binding is
            # person-only, provider execution is out of scope).
            "linkSocialAccount",
            "createSocialPostDraft",
            "freezeSocialPostVersion",
            "beginSocialPublication",
            "recordSocialPublicationObservation",
            "reconcileSocialPublication",
        }
    )


def test_exit_code_mapping():
    assert exit_code_for(None) == EXIT_SUCCESS
    assert exit_code_for("FORBIDDEN") == 1
    assert exit_code_for("STALE_SUBJECT") == 1
    assert exit_code_for("CONFLICT") == 1
    assert exit_code_for(PENDING_RECONCILIATION) == EXIT_PENDING_RECONCILIATION == 4

# WMS_CONTENT_DRAFT_ACTOR (plan §6 E-05 owner option): the default
# keeps agents proposing drafts; person-only removes them from that
# one seat. Read per request, so a changed environment applies to the
# next call without a restart.


def test_draft_actor_policy_default_keeps_agents_proposing(monkeypatch):
    monkeypatch.delenv("WMS_CONTENT_DRAFT_ACTOR", raising=False)
    assert draft_actor_policy() == "agent-or-human"
    assert authorize(info(AGENT), "putContentDraft")["kind"] == "agent"


@pytest.mark.parametrize("value", ["person-only", " Person-Only "])
def test_draft_actor_policy_person_only_rejects_agents(monkeypatch, value):
    monkeypatch.setenv("WMS_CONTENT_DRAFT_ACTOR", value)
    with pytest.raises(EngineError) as denied:
        authorize(info(AGENT), "putContentDraft")
    assert denied.value.code == "FORBIDDEN"
    assert "person-only" in denied.value.message
    # People keep the seat; the policy removes agents, not drafting.
    assert authorize(info(OPERATOR), "putContentDraft")["kind"] == "person"
    # The default agent surfaces are untouched by the draft policy.
    assert authorize(info(AGENT), "importShadowContent")["kind"] == "agent"
    with pytest.raises(EngineError) as still_human:
        authorize(info(AGENT), "recordContentDecision")
    assert still_human.value.code == "FORBIDDEN"


@pytest.mark.parametrize("value", ["persons-only", "human-only", "1"])
def test_draft_actor_policy_unknown_value_fails_closed(monkeypatch, value):
    monkeypatch.setenv("WMS_CONTENT_DRAFT_ACTOR", value)
    assert draft_actor_policy() == "person-only"
    with pytest.raises(EngineError) as denied:
        authorize(info(AGENT), "putContentDraft")
    assert denied.value.code == "FORBIDDEN"
    assert authorize(info(OPERATOR), "putContentDraft")["kind"] == "person"


def test_draft_actor_policy_is_read_per_request(monkeypatch):
    monkeypatch.setenv("WMS_CONTENT_DRAFT_ACTOR", "person-only")
    with pytest.raises(EngineError):
        authorize(info(AGENT), "putContentDraft")
    monkeypatch.setenv("WMS_CONTENT_DRAFT_ACTOR", "agent-or-human")
    assert authorize(info(AGENT), "putContentDraft")["kind"] == "agent"
    monkeypatch.delenv("WMS_CONTENT_DRAFT_ACTOR")
    assert draft_actor_policy() == "agent-or-human"
