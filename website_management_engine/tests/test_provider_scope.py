# -*- coding: utf-8 -*-
"""ADS-04 acceptance tests for the provider scope (Phase 2 / T2-02).

Revoking a provider's readiness disables only that scope. The other
provider and the local lead intake path remain independent.
"""
from __future__ import print_function


from ..providers import (
    ProviderReadiness,
    ProviderScope,
    build_default_scope,
)


def test_default_scope_has_three_providers():
    scope = build_default_scope()
    snapshot = scope.snapshot()
    assert set(snapshot.keys()) == {"local", "google", "openai"}


def test_each_provider_is_independently_enabled():
    scope = build_default_scope()
    assert scope.is_enabled("local")
    assert scope.is_enabled("google")
    assert scope.is_enabled("openai")


def test_revoking_openai_keeps_local_and_google_enabled():
    scope = build_default_scope()
    scope.revoke("openai")
    assert not scope.is_enabled("openai")
    assert scope.is_enabled("local")
    assert scope.is_enabled("google")


def test_revoking_openai_marks_reviewer_as_system_revoke():
    scope = build_default_scope()
    scope.revoke("openai")
    assert scope.snapshot()["openai"]["reviewer"] == "system:revoke"


def test_revoking_google_keeps_local_and_openai_enabled():
    scope = build_default_scope()
    scope.revoke("google")
    assert not scope.is_enabled("google")
    assert scope.is_enabled("local")
    assert scope.is_enabled("openai")


def test_revoking_local_lead_intake_keeps_ads_enabled():
    scope = build_default_scope()
    scope.revoke("local")
    assert not scope.is_enabled("local")
    assert scope.is_enabled("google")
    assert scope.is_enabled("openai")


def test_capability_check_returns_false_when_provider_disabled():
    scope = build_default_scope()
    assert scope.capability("openai", "preview") is True
    scope.revoke("openai")
    assert scope.capability("openai", "preview") is False


def test_capability_check_returns_false_for_unknown_provider():
    scope = build_default_scope()
    assert scope.capability("anthropic", "preview") is False


def test_revoking_unknown_provider_returns_none():
    scope = build_default_scope()
    assert scope.revoke("anthropic") is None


def test_record_overrides_prior_enabled_with_disabled():
    scope = ProviderScope()
    scope.record(ProviderReadiness("openai", "default", enabled=True))
    scope.record(ProviderReadiness("openai", "default", enabled=False))
    assert not scope.is_enabled("openai")


def test_revoked_provider_can_be_recorded_enabled_again():
    scope = build_default_scope()
    scope.revoke("openai")
    scope.record(ProviderReadiness("openai", "default", enabled=True, revision="openai-v2"))
    assert scope.is_enabled("openai")
    assert scope.snapshot()["openai"]["revision"] == "openai-v2"
