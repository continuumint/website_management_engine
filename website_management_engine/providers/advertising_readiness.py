# -*- coding: utf-8 -*-
"""Per-account advertising readiness registry (Phase 2 / T2-08).

Readiness is a separate concept from tenant entitlement or site
enablement. ``register`` stores capability evidence and expiry for
one account on one provider. ``is_ready`` evaluates the current
record. ``gate_dispatch`` rejects the dispatch with a structured
``BlockedReason`` when the record is missing, expired, or has
capabilities that do not match the requested operation.

Enabling a site must never enqueue or spend by itself. ``gate_dispatch``
requires both ``is_ready`` and a separate ``decision_hash``. Without a
decision, the gate blocks even if the account is enabled.
"""
from __future__ import print_function

__author__ = "bibow"

import time



class BlockedReason:
    """Structured reason a dispatch was blocked."""

    def __init__(self, code, **details):
        self.code = code
        self.details = details

    def as_dict(self):
        return {"code": self.code, "details": self.details}


def _evidence_dict(provider, account, capabilities, revision, reviewer, expires_at):
    return {
        "provider": provider,
        "account": account,
        "capabilities": sorted(set(capabilities or [])),
        "revision": revision,
        "reviewer": reviewer,
        "expires_at": expires_at,
    }


class AdvertisingReadinessRegistry:
    """Per-account per-provider readiness records."""

    def __init__(self):
        self._records = {}

    def register(self, provider, account, capabilities, revision, reviewer, expires_at, evidence=None):
        key = (provider, account)
        record = _evidence_dict(provider, account, capabilities, revision, reviewer, expires_at)
        if evidence is not None:
            record["evidence"] = evidence
        self._records[key] = record
        return record

    def revoke(self, provider, account, reason):
        key = (provider, account)
        if key not in self._records:
            return None
        self._records[key]["revoked_at"] = time.time()
        self._records[key]["revoked_reason"] = reason
        return self._records[key]

    def is_enabled(self, provider, account):
        record = self._records.get((provider, account))
        if record is None:
            return False
        if "revoked_at" in record:
            return False
        return True

    def is_ready(self, provider, account, capability, now=None):
        record = self._records.get((provider, account))
        if record is None:
            return False
        if "revoked_at" in record:
            return False
        now = now if now is not None else time.time()
        if record["expires_at"] <= now:
            return False
        if capability not in record["capabilities"]:
            return False
        return True

    def gate_dispatch(self, provider, account, capability, decision_hash, now=None):
        """Return (allowed, blocked_reason). decision_hash must be present."""
        if not decision_hash:
            return False, BlockedReason("missing_decision", provider=provider, account=account)
        if not self.is_enabled(provider, account):
            return False, BlockedReason("revoked", provider=provider, account=account)
        if not self.is_ready(provider, account, capability, now=now):
            record = self._records.get((provider, account)) or {}
            if "revoked_at" in record:
                return False, BlockedReason("revoked", provider=provider, account=account)
            if record and record.get("expires_at", 0) <= (now if now is not None else time.time()):
                return False, BlockedReason("expired", provider=provider, account=account)
            return False, BlockedReason("capability_missing", provider=provider, account=account, capability=capability)
        return True, None

    def snapshot(self):
        return {f"{provider}/{account}": record for (provider, account), record in self._records.items()}


__all__ = [
    "AdvertisingReadinessRegistry",
    "BlockedReason",
]
