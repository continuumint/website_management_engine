# -*- coding: utf-8 -*-
"""Ad decision service (Phase 2 / T2-04, ADS-02).

Binds a human decision to a canonical nested draft. The decision
hash covers tenant, provider/account, campaign children, creative,
landing URL, audience, bids, currency, period, schedule, operation
and maximum spend. The service records a single-use decision with
expiry, and re-checks the hash at dispatch. Replays return the
original decision without creating a new write. Concurrent
increases against an account budget ledger are serialized.

The service is intentionally synchronous and does not call out to
any provider. Live dispatch is the operator's responsibility.
"""
from __future__ import print_function

__author__ = "bibow"

import hashlib
import json
import threading
import time



class AdDecisionError(Exception):
    """Base error."""

    def __init__(self, reason, **context):
        super(AdDecisionError, self).__init__(reason)
        self.reason = reason
        self.context = context


class ForgedActor(AdDecisionError):
    pass


class ExpiredDecision(AdDecisionError):
    pass


class ChangedDraft(AdDecisionError):
    pass


class BudgetExceeded(AdDecisionError):
    pass


class ReplayedDecision(AdDecisionError):
    pass


class ActivationRequiresSeparateDecision(AdDecisionError):
    pass


class BudgetLedger:
    """Per-account budget ledger with serialized increases.

    ``reserve`` adds the requested amount to ``reserved`` only when
    the total stays under ``ceiling``. ``release`` returns the
    amount to ``available``. Concurrent callers serialize on a
    per-account lock so two simultaneous increases cannot exceed the
    ceiling.
    """

    def __init__(self, ceiling):
        self._ceiling = ceiling
        self._accounts = {}
        self._locks = {}

    def reserve(self, account, amount):
        if amount <= 0:
            raise BudgetExceeded("amount must be positive", account=account)
        self._lock(account)
        try:
            state = self._state_for(account)
            if state["reserved"] + amount > self._ceiling:
                raise BudgetExceeded(
                    "reservation would exceed ceiling",
                    account=account,
                    ceiling=self._ceiling,
                    reserved=state["reserved"],
                    requested=amount,
                )
            state["reserved"] += amount
            return state["reserved"]
        finally:
            self._unlock(account)

    def release(self, account, amount):
        if amount <= 0:
            raise BudgetExceeded("amount must be positive", account=account)
        self._lock(account)
        try:
            state = self._state_for(account)
            state["reserved"] = max(0, state["reserved"] - amount)
            return state["reserved"]
        finally:
            self._unlock(account)

    def _state_for(self, account):
        if account not in self._accounts:
            self._accounts[account] = {"reserved": 0}
        return self._accounts[account]

    def _lock(self, account):
        if account not in self._locks:
            self._locks[account] = threading.Lock()
        self._locks[account].acquire()

    def _unlock(self, account):
        self._locks[account].release()


def canonicalize_draft(draft):
    """Return a JSON-stable canonical representation of the draft.

    Nested fields are sorted by key; list order is preserved.
    Tuples, lists, dicts and scalars all serialize to plain JSON.
    """
    return json.dumps(draft, sort_keys=True, separators=(",", ":"), default=_json_default)


def _json_default(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError("cannot serialize %r" % (value,))


def hash_draft(draft):
    """Return a stable hash for the canonical draft."""
    payload = canonicalize_draft(draft).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


class Decision:
    """A single-use human decision bound to a draft hash."""

    def __init__(self, actor, policy_revision, draft_hash, expires_at, decision_id, allowed_operations, maximum_spend):
        self.actor = actor
        self.policy_revision = policy_revision
        self.draft_hash = draft_hash
        self.expires_at = expires_at
        self.decision_id = decision_id
        self.allowed_operations = set(allowed_operations or [])
        self.maximum_spend = maximum_spend
        self.consumed = False

    def is_expired(self, now):
        return now >= self.expires_at


class AdDecisionService:
    """Decision ledger and dispatch gate."""

    def __init__(self, ledger, actor_validator=None):
        self._ledger = ledger
        self._actor_validator = actor_validator or self._default_actor_validator
        self._decisions = {}
        self._consumed = set()
        self._audit = []

    def register(self, actor, policy_revision, draft, expires_at, allowed_operations, maximum_spend, decision_id=None):
        """Register a decision that authorizes one or more operations."""
        self._actor_validator(actor)
        draft_hash = hash_draft(draft)
        decision_id = decision_id or "dec-" + hashlib.sha256((draft_hash + actor["principal"]).encode()).hexdigest()[:16]
        decision = Decision(
            actor=actor,
            policy_revision=policy_revision,
            draft_hash=draft_hash,
            expires_at=expires_at,
            decision_id=decision_id,
            allowed_operations=allowed_operations,
            maximum_spend=maximum_spend,
        )
        self._decisions[decision_id] = decision
        self._audit.append({
            "event": "register",
            "actor": actor["principal"],
            "draft_hash": draft_hash,
            "decision_id": decision_id,
            "policy_revision": policy_revision,
            "expires_at": expires_at,
        })
        return decision

    def dispatch(self, decision_id, draft, operation, account, amount, now=None):
        """Verify and consume a decision. Returns the reservation amount."""
        if decision_id not in self._decisions:
            raise ExpiredDecision("decision not found", decision_id=decision_id)
        decision = self._decisions[decision_id]
        now = now if now is not None else time.time()
        if decision.is_expired(now):
            raise ExpiredDecision("decision expired", decision_id=decision_id)
        if decision.consumed:
            raise ReplayedDecision("decision already consumed", decision_id=decision_id)
        if decision_id in self._consumed:
            raise ReplayedDecision("decision already consumed", decision_id=decision_id)
        if hash_draft(draft) != decision.draft_hash:
            raise ChangedDraft("draft does not match decision", decision_id=decision_id)
        if operation not in decision.allowed_operations:
            raise ActivationRequiresSeparateDecision(
                "operation is not allowed without a separate decision",
                decision_id=decision_id,
                operation=operation,
            )
        if amount > decision.maximum_spend:
            raise BudgetExceeded(
                "amount exceeds decision maximum spend",
                decision_id=decision_id,
                maximum_spend=decision.maximum_spend,
                requested=amount,
            )
        reservation = self._ledger.reserve(account, amount)
        decision.consumed = True
        self._consumed.add(decision_id)
        self._audit.append({
            "event": "dispatch",
            "decision_id": decision_id,
            "actor": decision.actor["principal"],
            "draft_hash": decision.draft_hash,
            "operation": operation,
            "account": account,
            "amount": amount,
            "reserved_total": reservation,
        })
        return reservation

    def replay(self, decision_id, draft, operation, account, amount):
        """Replay a consumed decision; the reservation is not redone."""
        if decision_id not in self._decisions:
            raise ExpiredDecision("decision not found", decision_id=decision_id)
        decision = self._decisions[decision_id]
        if not decision.consumed and decision_id not in self._consumed:
            raise ExpiredDecision("decision was not consumed", decision_id=decision_id)
        if hash_draft(draft) != decision.draft_hash:
            raise ChangedDraft("draft does not match decision", decision_id=decision_id)
        if operation not in decision.allowed_operations:
            raise ActivationRequiresSeparateDecision(
                "operation is not allowed without a separate decision",
                decision_id=decision_id,
                operation=operation,
            )
        self._audit.append({
            "event": "replay",
            "decision_id": decision_id,
            "actor": decision.actor["principal"],
            "draft_hash": decision.draft_hash,
            "operation": operation,
            "account": account,
            "amount": amount,
        })
        return True

    @staticmethod
    def _default_actor_validator(actor):
        if not isinstance(actor, dict):
            raise ForgedActor("actor must be a dict", actor=actor)
        if "principal" not in actor or not actor["principal"]:
            raise ForgedActor("actor must carry a non-empty principal", actor=actor)
        if "tenant" not in actor or not actor["tenant"]:
            raise ForgedActor("actor must carry a tenant", actor=actor)


__all__ = [
    "ActivationRequiresSeparateDecision",
    "AdDecisionError",
    "AdDecisionService",
    "BudgetExceeded",
    "BudgetLedger",
    "ChangedDraft",
    "Decision",
    "ExpiredDecision",
    "ForgedActor",
    "ReplayedDecision",
    "canonicalize_draft",
    "hash_draft",
]
