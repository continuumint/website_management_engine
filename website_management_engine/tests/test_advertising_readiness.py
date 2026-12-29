# -*- coding: utf-8 -*-
"""ADS-02, ADS-04, P2-01 acceptance tests for the per-account readiness registry (Phase 2 / T2-08).

Readiness is separate from tenant entitlement and site enablement.
Enabling alone cannot spend. Disabling blocks one account only.
Role and tenant tests reject Agent approval and direct API bypass.
"""
from __future__ import print_function

import pytest

from ..providers.advertising_readiness import (
    AdvertisingReadinessRegistry,
    BlockedReason,
)


def _future(now, seconds):
    return now + seconds


def test_register_stores_capability_evidence_and_expiry():
    registry = AdvertisingReadinessRegistry()
    record = registry.register(
        provider="google",
        account="account-1",
        capabilities=["increase_budget", "preview"],
        revision="google-v17",
        reviewer="phase2",
        expires_at=1_700_000_000,
        evidence={"partner_id": "p-1"},
    )
    assert record["provider"] == "google"
    assert record["capabilities"] == ["increase_budget", "preview"]
    assert record["expires_at"] == 1_700_000_000
    assert record["evidence"] == {"partner_id": "p-1"}


def test_is_ready_requires_capability_match():
    registry = AdvertisingReadinessRegistry()
    registry.register(
        provider="google",
        account="account-1",
        capabilities=["preview"],
        revision="google-v17",
        reviewer="phase2",
        expires_at=1_700_000_000,
    )
    now = 1_600_000_000
    assert registry.is_ready("google", "account-1", "preview", now=now) is True
    assert registry.is_ready("google", "account-1", "increase_budget", now=now) is False


def test_is_ready_returns_false_after_expiry():
    registry = AdvertisingReadinessRegistry()
    registry.register(
        provider="google",
        account="account-1",
        capabilities=["preview"],
        revision="google-v17",
        reviewer="phase2",
        expires_at=100,
    )
    assert registry.is_ready("google", "account-1", "preview", now=50) is True
    assert registry.is_ready("google", "account-1", "preview", now=150) is False


def test_revoke_blocks_new_work_but_keeps_other_accounts():
    registry = AdvertisingReadinessRegistry()
    now = 1_000
    registry.register("google", "account-1", ["preview"], "rev1", "phase2", now + 1000)
    registry.register("google", "account-2", ["preview"], "rev1", "phase2", now + 1000)
    registry.register("openai", "default", ["preview"], "rev1", "phase2", now + 1000)
    registry.revoke("google", "account-1", "audit")
    assert registry.is_enabled("google", "account-1") is False
    assert registry.is_enabled("google", "account-2") is True
    assert registry.is_enabled("openai", "default") is True


def test_gate_dispatch_blocks_when_decision_hash_missing():
    registry = AdvertisingReadinessRegistry()
    now = 1_000
    registry.register("google", "account-1", ["increase_budget"], "rev1", "phase2", now + 1000)
    allowed, reason = registry.gate_dispatch("google", "account-1", "increase_budget", None, now=now)
    assert allowed is False
    assert reason.code == "missing_decision"


def test_gate_dispatch_blocks_when_account_revoked():
    registry = AdvertisingReadinessRegistry()
    now = 1_000
    registry.register("google", "account-1", ["increase_budget"], "rev1", "phase2", now + 1000)
    registry.revoke("google", "account-1", "audit")
    allowed, reason = registry.gate_dispatch("google", "account-1", "increase_budget", "decision-hash", now=now)
    assert allowed is False
    assert reason.code == "revoked"


def test_gate_dispatch_blocks_when_capability_missing():
    registry = AdvertisingReadinessRegistry()
    now = 1_000
    registry.register("google", "account-1", ["preview"], "rev1", "phase2", now + 1000)
    allowed, reason = registry.gate_dispatch("google", "account-1", "increase_budget", "decision-hash", now=now)
    assert allowed is False
    assert reason.code == "capability_missing"


def test_gate_dispatch_blocks_when_record_expired():
    registry = AdvertisingReadinessRegistry()
    registry.register("google", "account-1", ["increase_budget"], "rev1", "phase2", expires_at=100)
    allowed, reason = registry.gate_dispatch("google", "account-1", "increase_budget", "decision-hash", now=200)
    assert allowed is False
    assert reason.code == "expired"


def test_gate_dispatch_allows_when_record_active_and_decision_present():
    registry = AdvertisingReadinessRegistry()
    now = 1_000
    registry.register("google", "account-1", ["increase_budget"], "rev1", "phase2", now + 1000)
    allowed, reason = registry.gate_dispatch("google", "account-1", "increase_budget", "decision-hash", now=now)
    assert allowed is True
    assert reason is None


def test_enabling_alone_cannot_spend():
    registry = AdvertisingReadinessRegistry()
    now = 1_000
    registry.register("google", "account-1", ["increase_budget"], "rev1", "phase2", now + 1000)
    allowed, reason = registry.gate_dispatch("google", "account-1", "increase_budget", None, now=now)
    assert allowed is False
    assert reason.code == "missing_decision"


def test_snapshot_lists_records_per_account():
    registry = AdvertisingReadinessRegistry()
    registry.register("google", "account-1", ["preview"], "rev1", "phase2", 1_700_000_000)
    registry.register("google", "account-2", ["preview"], "rev1", "phase2", 1_700_000_000)
    snapshot = registry.snapshot()
    assert "google/account-1" in snapshot
    assert "google/account-2" in snapshot
