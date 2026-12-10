# -*- coding: utf-8 -*-
"""Handoff state-machine and HMAC determinism (S2-2).

Pure-logic tests: no database is touched."""
from __future__ import annotations

import pytest

from website_management_engine.utils.crypto import (
    canonical_json,
    content_hash,
    hmac_payload,
    resolve_hmac_key,
)
from website_management_engine.utils.errors import (
    EngineError,
    TENANT_SECRET_REQUIRED,
)
from website_management_engine.utils.lifecycle import (
    HANDOFF_ALLOWED,
    SESSION_ALLOWED,
    assert_transition,
)

pytestmark = pytest.mark.unit

PAYLOAD = {"fields": {"email": "a@b.co"}, "consent_policy_version": "c1"}
KEY = b"tenant-key"


def test_transition_table_covers_plan_7():
    """Prepared -> Submitting -> Received | PendingReconciliation/Failed,
    Failed -> Prepared, Prepared -> Cancelled, terminals closed."""
    assert HANDOFF_ALLOWED["Prepared"] == {"Submitting", "Cancelled"}
    assert HANDOFF_ALLOWED["Submitting"] == {
        "Received",
        "PendingReconciliation",
        "Failed",
    }
    assert HANDOFF_ALLOWED["PendingReconciliation"] == {"Received", "Failed"}
    assert HANDOFF_ALLOWED["Failed"] == {"Prepared"}
    assert HANDOFF_ALLOWED["Received"] == set()
    assert HANDOFF_ALLOWED["Cancelled"] == set()


def test_valid_transitions_pass():
    assert_transition(HANDOFF_ALLOWED, "Prepared", "Submitting", "lead handoff")
    assert_transition(
        HANDOFF_ALLOWED, "Submitting", "PendingReconciliation", "lead handoff"
    )
    assert_transition(
        HANDOFF_ALLOWED, "PendingReconciliation", "Received", "lead handoff"
    )
    assert_transition(HANDOFF_ALLOWED, "Failed", "Prepared", "lead handoff")


def test_invalid_transitions_rejected():
    for current, target in (
        ("Prepared", "Received"),
        ("Prepared", "Failed"),
        ("Received", "Prepared"),
        ("Submitting", "Cancelled"),
        ("Cancelled", "Prepared"),
        ("PendingReconciliation", "Submitting"),
    ):
        with pytest.raises(EngineError) as exc:
            assert_transition(HANDOFF_ALLOWED, current, target, "lead handoff")
        assert exc.value.code == "INVALID_TRANSITION", (current, target)


def test_session_lifecycle():
    assert_transition(SESSION_ALLOWED, "active", "expired", "assistant session")
    with pytest.raises(EngineError):
        assert_transition(SESSION_ALLOWED, "expired", "active", "assistant session")


def test_canonical_json_is_order_independent():
    assert canonical_json({"a": 1, "b": 2}) == canonical_json({"b": 2, "a": 1})
    assert content_hash(PAYLOAD) == content_hash(dict(reversed(list(PAYLOAD.items()))))


def test_hmac_deterministic_and_discriminating():
    assert hmac_payload(KEY, PAYLOAD) == hmac_payload(KEY, PAYLOAD)
    assert hmac_payload(KEY, PAYLOAD) != hmac_payload(KEY, {**PAYLOAD, "n": 2})
    assert len(hmac_payload(KEY, PAYLOAD)) == 64
    # Same key, same content through a differently-shaped dict still binds.
    assert hmac_payload(KEY, {"x": "y", "z": 1}) == hmac_payload(
        KEY, {"z": 1, "x": "y"}
    )


def test_hmac_changes_with_key():
    assert hmac_payload(KEY, PAYLOAD) != hmac_payload(b"other", PAYLOAD)


def test_missing_secret_reference_fails_closed():
    with pytest.raises(EngineError) as exc:
        resolve_hmac_key({"hmac_secret_ref": ""})
    assert exc.value.code == TENANT_SECRET_REQUIRED
