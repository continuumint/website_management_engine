# -*- coding: utf-8 -*-
"""Deterministic engine jobs (S3-2), registered PAUSED by default.

Plan §5 / §6: gates never pass by default and nothing runs
automatically. Each job is a pure code-level function invoked only
explicitly by its caller; this module is the *only* scheduler-facing
surface and every registered entry is created **paused**. Enabling a
job is a deployment decision made by explicitly flipping the entry in
code review — no engine query, mutation, or default code path runs a
job or flips one.

Runtime scope: each job's queries run inside the bound
``Config.db_session``'s RLS scope. On the SQLite test fixture that
covers everything; on PostgreSQL the scheduler invokes the function
once per tenant partition with ``app.tenant_id`` set (see
``utils/rls.set_rls_context``), so a job can never sweep across
tenants by construction.
"""
from __future__ import print_function

__author__ = "bibow"

import importlib
from typing import Any, Dict, Tuple


class JobSpec:
    """One scheduler entry. ``enabled=False`` is the pilot default."""

    __slots__ = ("name", "callable_path", "schedule", "enabled", "description")

    def __init__(
        self,
        name: str,
        callable_path: str,
        schedule: str,
        description: str,
        enabled: bool = False,
    ):
        self.name = name
        self.callable_path = callable_path
        self.schedule = schedule
        self.description = description
        self.enabled = enabled

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "callable": self.callable_path,
            "schedule": self.schedule,
            "enabled": self.enabled,
            "description": self.description,
        }


JOB_REGISTRY: Tuple[JobSpec, ...] = (
    JobSpec(
        name="session-expiry",
        callable_path=(
            "website_management_engine.rules.session_expiry:"
            "expire_due_sessions"
        ),
        schedule="*/5 * * * *",
        description=(
            "Expire AssistantSession rows past their expires_at per the "
            "pinned AssistantConfigVersion policy. PAUSED by default."
        ),
    ),
    JobSpec(
        name="handoff-retention",
        callable_path=(
            "website_management_engine.rules.handoff_retention:"
            "apply_handoff_retention"
        ),
        schedule="0 3 * * *",
        description=(
            "Sweep terminal LeadHandoff rows past the retention window "
            "and flag them to the Marketing Engine via deduped outbox "
            "events. Durations are pilot defaults pending tenant "
            "approval (architecture §8: 90-day lead retention). "
            "PAUSED by default."
        ),
    ),
    JobSpec(
        name="receipt-reconciliation",
        callable_path=(
            "website_management_engine.rules.receipt_reconciliation:"
            "reconcile_pending_handoffs"
        ),
        schedule="*/10 * * * *",
        description=(
            "Reconcile PendingReconciliation handoffs and stale "
            "Submitting handoffs against recorded receipt evidence, "
            "keyed by the ORIGINAL submission_key (no key is ever "
            "re-minted). One lookup per handoff. Requires the "
            "Marketing-side certified receipt lookup (E-03 exit gate); "
            "without a lookup the sweep reports and changes nothing. "
            "PAUSED by default."
        ),
    ),
)


# Retention durations are pilot defaults PENDING TENANT APPROVAL
# (architecture §8; analysis §6 item 6). They are configuration here —
# the job accepts `durations` — and are never hard behavior.
DEFAULT_RETENTION_DAYS = {"Received": 90, "Failed": 180, "Cancelled": 90}
DEFAULT_SUBMITTING_STALE_SECONDS = 900


def all_jobs() -> Tuple[JobSpec, ...]:
    """Every registered entry (regardless of pause state)."""
    return JOB_REGISTRY


def enabled_jobs() -> Tuple[JobSpec, ...]:
    """Scheduler contract: resolve only explicitly enabled entries.

    Empty while the pilot pause holds — the default.
    """
    return tuple(spec for spec in JOB_REGISTRY if spec.enabled)


def resolve_callable(spec: JobSpec):
    """Import the job function lazily (models register by then)."""
    module_path, _, attribute = spec.callable_path.partition(":")
    return getattr(importlib.import_module(module_path), attribute)


def scheduler_actor(job_name: str) -> dict:
    """Audited actor for a job invocation (never a person claim)."""
    return {
        "principal": f"scheduler:{job_name}",
        "kind": "scheduler",
        "on_behalf_of": None,
        "partition_key": None,
        "roles": ["scheduler"],
    }


__all__ = [
    "JobSpec",
    "JOB_REGISTRY",
    "DEFAULT_RETENTION_DAYS",
    "DEFAULT_SUBMITTING_STALE_SECONDS",
    "all_jobs",
    "enabled_jobs",
    "resolve_callable",
    "scheduler_actor",
]
