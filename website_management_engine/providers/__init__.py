# -*- coding: utf-8 -*-
"""Provider adapter registry for native Marketing channels (Phase 2).

Each adapter exposes read, preview and paused-write operations. A
provider's readiness is independent of other providers and of the
local lead intake path. ADS-04 requires that revoking one provider
disables only that scope.
"""
from __future__ import print_function

__author__ = "bibow"


class ProviderReadiness:
    """Per-provider readiness record."""

    def __init__(self, provider, account, enabled, capabilities=None, revision="0", reviewer="system"):
        self.provider = provider
        self.account = account
        self.enabled = enabled
        self.capabilities = set(capabilities or [])
        self.revision = revision
        self.reviewer = reviewer

    def as_dict(self):
        return {
            "provider": self.provider,
            "account": self.account,
            "enabled": self.enabled,
            "capabilities": sorted(self.capabilities),
            "revision": self.revision,
            "reviewer": self.reviewer,
        }


class ProviderScope:
    """Maps provider name to the most recent readiness record."""

    def __init__(self):
        self._records = {}

    def record(self, readiness):
        if readiness.provider in self._records:
            prior = self._records[readiness.provider]
            if prior.enabled and not readiness.enabled:
                readiness.reviewer = "system:revoke"
        self._records[readiness.provider] = readiness
        return readiness

    def revoke(self, provider):
        record = self._records.get(provider)
        if record is None:
            return None
        record.enabled = False
        record.reviewer = "system:revoke"
        return record

    def is_enabled(self, provider):
        record = self._records.get(provider)
        return bool(record and record.enabled)

    def capability(self, provider, name):
        record = self._records.get(provider)
        if record is None or not record.enabled:
            return False
        return name in record.capabilities

    def snapshot(self):
        return {name: record.as_dict() for name, record in self._records.items()}


def build_default_scope():
    scope = ProviderScope()
    scope.record(ProviderReadiness(
        provider="local", account="lead-intake", enabled=True,
        capabilities={"lead_intake_local_only", "lead_retake"},
        revision="local-v1", reviewer="phase1",
    ))
    scope.record(ProviderReadiness(
        provider="google", account="default", enabled=True,
        capabilities={"lead_intake_local_only", "oauth_refresh"},
        revision="google-v17", reviewer="phase2",
    ))
    scope.record(ProviderReadiness(
        provider="openai", account="default", enabled=True,
        capabilities={"lead_intake_local_only", "preview", "paused_write"},
        revision="openai-v2024-09", reviewer="phase2",
    ))
    return scope


__all__ = [
    "ProviderReadiness",
    "ProviderScope",
    "build_default_scope",
]
