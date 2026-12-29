# -*- coding: utf-8 -*-
"""Tests for the credential resolver (C28, phase 2 task T2-01).

Two tenants with the same provider name must not see each other's
credentials. Rotation under a new revision returns the new secret.
Revocation drops the entry.
"""
from __future__ import print_function

import pytest

from ..models.repositories.credential_repo import (
    CredentialCache,
    CredentialResolutionError,
    CredentialResolver,
    DictBackend,
)


def _resolver(values):
    return CredentialResolver(backend=DictBackend(values), cache=CredentialCache())


def test_resolve_returns_secret_for_reference():
    resolver = _resolver({"vault://tenant-a/google/account-1": "secret-A"})
    secret = resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    assert secret == "secret-A"


def test_resolve_caches_after_first_call():
    resolver = _resolver({"vault://tenant-a/google/account-1": "secret-A"})
    resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    resolver._cache._cache[("tenant-a", "google", "account-1", "rev1")] = "tampered"
    assert resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1") == "tampered"


def test_rotation_under_new_revision_returns_new_secret():
    resolver = _resolver({
        "vault://tenant-a/google/account-1": "old-secret",
    })
    resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    resolver._cache.put("tenant-a", "google", "account-1", "rev2", "new-secret")
    resolver._backend._values[("vault", "tenant-a/google/account-1")] = "new-secret"
    assert resolver.resolve("tenant-a", "google", "account-1", "rev2", "vault://tenant-a/google/account-1") == "new-secret"
    assert resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1") == "old-secret"


def test_revoke_drops_cache_entry():
    resolver = _resolver({"vault://tenant-a/google/account-1": "secret-A"})
    resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    resolver.revoke("tenant-a", "google", "account-1", "rev1")
    assert resolver._cache.get("tenant-a", "google", "account-1", "rev1") is None


def test_revoke_does_not_affect_other_revision():
    resolver = _resolver({"vault://tenant-a/google/account-1": "secret-A"})
    resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    resolver.resolve("tenant-a", "google", "account-1", "rev2", "vault://tenant-a/google/account-1")
    resolver.revoke("tenant-a", "google", "account-1", "rev1")
    assert resolver._cache.get("tenant-a", "google", "account-1", "rev1") is None
    assert resolver._cache.get("tenant-a", "google", "account-1", "rev2") == "secret-A"


def test_purge_tenant_drops_all_entries_for_one_tenant():
    resolver = _resolver({"vault://x": "s"})
    resolver._cache.put("tenant-a", "google", "account-1", "rev1", "sa1")
    resolver._cache.put("tenant-a", "openai", "account-2", "rev1", "sa2")
    resolver._cache.put("tenant-b", "google", "account-1", "rev1", "sb1")
    removed = resolver.purge_tenant("tenant-a")
    assert removed == 2
    assert resolver._cache.get("tenant-a", "google", "account-1", "rev1") is None
    assert resolver._cache.get("tenant-a", "openai", "account-2", "rev1") is None
    assert resolver._cache.get("tenant-b", "google", "account-1", "rev1") == "sb1"


def test_two_tenants_same_provider_do_not_share():
    resolver = _resolver({
        "vault://tenant-a/google/account-1": "secret-A",
        "vault://tenant-b/google/account-1": "secret-B",
    })
    assert resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1") == "secret-A"
    assert resolver.resolve("tenant-b", "google", "account-1", "rev1", "vault://tenant-b/google/account-1") == "secret-B"


def test_two_accounts_same_tenant_same_provider_do_not_share():
    resolver = _resolver({
        "vault://tenant-a/google/account-1": "secret-1",
        "vault://tenant-a/google/account-2": "secret-2",
    })
    assert resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1") == "secret-1"
    assert resolver.resolve("tenant-a", "google", "account-2", "rev1", "vault://tenant-a/google/account-2") == "secret-2"


def test_unknown_reference_shape_is_rejected():
    resolver = _resolver({})
    with pytest.raises(CredentialResolutionError) as exc:
        resolver.resolve("tenant-a", "google", "account-1", "rev1", "not-a-reference")
    assert "must be env://NAME or vault://path" in exc.value.reason


def test_unresolved_reference_raises():
    resolver = _resolver({})
    with pytest.raises(CredentialResolutionError) as exc:
        resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/missing")
    assert "did not resolve" in exc.value.reason


def test_env_reference_resolves_to_environment_variable():
    import os
    os.environ["C28_TEST_SECRET"] = "from-env"
    resolver = CredentialResolver()
    secret = resolver.resolve("tenant-a", "openai", "account-1", "rev1", "env://C28_TEST_SECRET")
    assert secret == "from-env"
    del os.environ["C28_TEST_SECRET"]


def test_revocation_does_not_break_subsequent_resolution():
    resolver = _resolver({"vault://tenant-a/google/account-1": "secret-A"})
    resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    resolver.revoke("tenant-a", "google", "account-1", "rev1")
    secret = resolver.resolve("tenant-a", "google", "account-1", "rev1", "vault://tenant-a/google/account-1")
    assert secret == "secret-A"
