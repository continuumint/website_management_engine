# -*- coding: utf-8 -*-
"""Handoff retention sweep (S3-2): `handoff-retention`.

The engine stores no contact PII (E-PII-01); durable lead retention is
the Marketing Engine's restricted-inbox/export decision (S0-4
register). The engine's retention duty this wave is to *flag* every
terminal LeadHandoff whose retention window has closed, via deduped
outbox events carrying identifiers and the payload fingerprint only.

Retention durations are pilot defaults PENDING TENANT APPROVAL
(architecture §8 proposes 90 days for lead retention, confirmed
against the tenant's sales cycle and legal basis). ``durations``
overrides per recovery state; the defaults are documented, not
approved.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime

from ..handlers.config import Config
from ..models.repositories import get_repo
from . import DEFAULT_RETENTION_DAYS, scheduler_actor

HANDOFF_RETENTION_JOB_NAME = "handoff-retention"


def apply_handoff_retention(
    session=None,
    *,
    now=None,
    durations=None,
    limit=None,
    job_name=HANDOFF_RETENTION_JOB_NAME,
):
    """Flag terminal handoffs past their retention window.

    Returns ``{"reviewed": N, "flagged": M}``. Idempotent: the outbox
    dedupe (partition + operation + stable payload) makes repeated
    sweeps emit one event per handoff, forever — the payload holds
    only stable columns (uuid, key, fingerprint, states), never
    wall-clock deltas.
    """
    session = session if session is not None else Config.db_session
    now = now or datetime.datetime.now(datetime.timezone.utc)
    windows = DEFAULT_RETENTION_DAYS if durations is None else dict(durations)
    handoff_repo = get_repo("lead_handoff")
    outbox_repo = get_repo("outbox_event")
    actor = scheduler_actor(job_name)
    reviewed = 0
    flagged = 0
    for recovery_state, days in windows.items():
        horizon = now - datetime.timedelta(days=int(days))
        for row in handoff_repo.list_terminal_before(
            recovery_state=recovery_state, older_than=horizon, limit=limit
        ):
            reviewed += 1
            payload = {
                "handoff_uuid": row.handoff_uuid,
                "recovery_state": row.recovery_state,
                "submission_key": row.submission_key,
                "confirmed_payload_hmac": row.confirmed_payload_hmac,
                "consent_policy_version": row.consent_policy_version,
                "created_at": str(row.created_at),
            }
            exists = outbox_repo.exists_with_dedupe(
                partition_key=row.partition_key,
                operation="lead_handoff.retention_window_open",
                subject_type="lead_handoff",
                subject_uuid=row.handoff_uuid,
                payload=payload,
            )
            outbox_repo.append_outbox(
                session,
                partition_key=row.partition_key,
                site_uuid=row.site_uuid,
                operation="lead_handoff.retention_window_open",
                subject_type="lead_handoff",
                subject_uuid=row.handoff_uuid,
                payload=payload,
                actor=actor,
            )
            # The outbox dedupes: a repeated sweep re-emits nothing.
            if not exists:
                flagged += 1
    session.commit()
    return {"reviewed": reviewed, "flagged": flagged}


__all__ = ["apply_handoff_retention", "HANDOFF_RETENTION_JOB_NAME"]
