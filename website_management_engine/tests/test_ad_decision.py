# -*- coding: utf-8 -*-
"""ADS-02 acceptance tests for the ad decision service (Phase 2 / T2-04).

Forged actors, replayed decisions, changed drafts, and overlapping
budget increases are rejected before any provider dispatch.
"""
import time

import pytest

from ..providers.ad_decision import (
    ActivationRequiresSeparateDecision,
    AdDecisionService,
    BudgetExceeded,
    BudgetLedger,
    ChangedDraft,
    ExpiredDecision,
    ForgedActor,
    ReplayedDecision,
    canonicalize_draft,
    hash_draft,
)


PERSON = {"principal": "alice", "tenant": "tenant-a", "kind": "person"}


def test_canonicalize_draft_is_stable_across_key_order():
    a = canonicalize_draft({"b": 1, "a": 2, "nested": {"x": 3, "y": 4}})
    b = canonicalize_draft({"a": 2, "nested": {"y": 4, "x": 3}, "b": 1})
    assert a == b


def test_hash_changes_with_nested_child():
    base = {
        "tenant": "tenant-a",
        "provider": "google",
        "account": "account-1",
        "operation": "increase_budget",
        "children": [{"campaign_id": "c-1", "creative": "creative-1"}],
        "audience": {"age": "25-34"},
        "bids": {"max_cpc": 1.5},
        "currency": "USD",
        "period": {"start": "2026-01-01", "end": "2026-12-31"},
        "schedule": {"weekdays": ["mon", "tue"]},
        "maximum_spend": 100,
    }
    modified = dict(base)
    modified["children"] = [{"campaign_id": "c-2", "creative": "creative-1"}]
    assert hash_draft(base) != hash_draft(modified)


def test_hash_changes_with_target_audience():
    base = {"audience": {"age": "25-34"}}
    modified = {"audience": {"age": "25-44"}}
    assert hash_draft(base) != hash_draft(modified)


def test_hash_changes_with_maximum_spend():
    base = {"maximum_spend": 100}
    modified = {"maximum_spend": 200}
    assert hash_draft(base) != hash_draft(modified)


def test_hash_changes_with_approver():
    base = {"approver": "alice"}
    modified = {"approver": "bob"}
    assert hash_draft(base) != hash_draft(modified)


def test_register_rejects_forged_actor():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    with pytest.raises(ForgedActor):
        service.register(actor={"principal": ""}, policy_revision="v1", draft={}, expires_at=1000, allowed_operations=["increase_budget"], maximum_spend=100)


def test_register_rejects_actor_without_tenant():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    with pytest.raises(ForgedActor):
        service.register(actor={"principal": "alice"}, policy_revision="v1", draft={}, expires_at=1000, allowed_operations=["increase_budget"], maximum_spend=100)


def test_dispatch_rejects_changed_draft():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 100}
    modified = {"tenant": "tenant-a", "amount": 200}
    decision = service.register(actor=PERSON, policy_revision="v1", draft=draft, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=500)
    with pytest.raises(ChangedDraft):
        service.dispatch(decision.decision_id, modified, "increase_budget", "account-1", 100)


def test_dispatch_rejects_expired_decision():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 100}
    decision = service.register(actor=PERSON, policy_revision="v1", draft=draft, expires_at=time.time() - 1, allowed_operations=["increase_budget"], maximum_spend=500)
    with pytest.raises(ExpiredDecision):
        service.dispatch(decision.decision_id, draft, "increase_budget", "account-1", 100)


def test_dispatch_rejects_replay():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 100}
    decision = service.register(actor=PERSON, policy_revision="v1", draft=draft, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=500)
    service.dispatch(decision.decision_id, draft, "increase_budget", "account-1", 100)
    with pytest.raises(ReplayedDecision):
        service.dispatch(decision.decision_id, draft, "increase_budget", "account-1", 100)


def test_dispatch_rejects_operation_not_in_allowed_set():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 100}
    decision = service.register(actor=PERSON, policy_revision="v1", draft=draft, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=500)
    with pytest.raises(ActivationRequiresSeparateDecision):
        service.dispatch(decision.decision_id, draft, "activate", "account-1", 100)


def test_dispatch_rejects_amount_above_maximum_spend():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 600}
    decision = service.register(actor=PERSON, policy_revision="v1", draft=draft, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=500)
    with pytest.raises(BudgetExceeded):
        service.dispatch(decision.decision_id, draft, "increase_budget", "account-1", 600)


def test_concurrent_increases_cannot_exceed_ceiling():
    import threading
    ledger = BudgetLedger(ceiling=500)
    service = AdDecisionService(ledger)
    draft_a = {"tenant": "tenant-a", "amount": 300, "version": 1}
    draft_b = {"tenant": "tenant-a", "amount": 300, "version": 2}
    decision_a = service.register(actor=PERSON, policy_revision="v1", draft=draft_a, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=400)
    decision_b = service.register(actor=PERSON, policy_revision="v1", draft=draft_b, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=400)
    results = []

    def do(decision, draft_for_dispatch):
        try:
            service.dispatch(decision.decision_id, draft_for_dispatch, "increase_budget", "account-1", 300)
            results.append("ok")
        except BudgetExceeded as exc:
            results.append(str(exc))

    threads = [
        threading.Thread(target=do, args=(decision_a, draft_a)),
        threading.Thread(target=do, args=(decision_b, draft_b)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 1
    refused = [r for r in results if "exceed ceiling" in r or "already consumed" in r]
    assert len(refused) >= 1


def test_replay_records_without_creating_a_new_reservation():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 100}
    decision = service.register(actor=PERSON, policy_revision="v1", draft=draft, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=500)
    service.dispatch(decision.decision_id, draft, "increase_budget", "account-1", 100)
    reservation_total = service.replay(decision.decision_id, draft, "increase_budget", "account-1", 100)
    assert reservation_total is True
    audit = [a for a in service._audit if a["decision_id"] == decision.decision_id]
    assert len(audit) == 3
    events = [a["event"] for a in audit]
    assert events == ["register", "dispatch", "replay"]


def test_audit_records_actor_hash_policy_reservation():
    service = AdDecisionService(BudgetLedger(ceiling=1000))
    draft = {"tenant": "tenant-a", "amount": 100}
    decision = service.register(actor=PERSON, policy_revision="policy-v1", draft=draft, expires_at=time.time() + 60, allowed_operations=["increase_budget"], maximum_spend=500)
    service.dispatch(decision.decision_id, draft, "increase_budget", "account-1", 100)
    audit = service._audit
    register = [a for a in audit if a["event"] == "register"][0]
    dispatch = [a for a in audit if a["event"] == "dispatch"][0]
    assert register["actor"] == "alice"
    assert register["draft_hash"].startswith("sha256:")
    assert register["policy_revision"] == "policy-v1"
    assert dispatch["actor"] == "alice"
    assert dispatch["draft_hash"] == register["draft_hash"]
    assert dispatch["account"] == "account-1"
    assert dispatch["amount"] == 100
