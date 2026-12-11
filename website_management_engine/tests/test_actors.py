# -*- coding: utf-8 -*-
"""S0-3: actor derivation, role/action matrix, forged-actor rejection.

Pure-logic tests: no database is touched, so no RLS claim is possible
or made."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from website_management_engine.utils.actors import (
    ALL_MUTATIONS,
    authorize,
    derive_partition,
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
    actor = authorize(info(OPERATOR), "createTenant")
    assert actor["partition_key"] == "ep1#part1"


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
