# -*- coding: utf-8 -*-
"""Session expiry job (S3-2): `session-expiry`.

A deterministic function over stored rows + ``now``. Nothing schedules
itself: the registry entry (see ``rules``) is created paused, and only
an explicit invocation applies expiry. Expiry reuses the same guarded
repository transition as the expireAssistantSession mutation (audit
transition appended, idempotent replays).
"""
from __future__ import print_function

__author__ = "bibow"

import datetime

from ..handlers.config import Config
from ..models.repositories import get_repo
from . import scheduler_actor

SESSION_EXPIRY_JOB_NAME = "session-expiry"


def expire_due_sessions(
    session=None,
    *,
    now=None,
    limit=None,
    job_name=SESSION_EXPIRY_JOB_NAME,
):
    """Expire every active session whose ``expires_at`` is past
    ``now`` (per the pinned config version's session policy).

    Returns ``{"checked": N, "closed": N}``. Deterministic and
    idempotent: a second run over unchanged data closes nothing (the
    transition ``expired -> expired`` replays as no-op). Must be
    invoked explicitly — registering it never runs it (plan §5).
    """
    session = session if session is not None else Config.db_session
    now = now or datetime.datetime.now(datetime.timezone.utc)
    session_repo = get_repo("assistant_session")
    due = session_repo.list_due(now=now, limit=limit)
    actor = scheduler_actor(job_name)
    closed = 0
    changed = False
    for row in due:
        _, created = session_repo.expire_session(
            session,
            partition_key=row.partition_key,
            session_uuid=row.session_uuid,
            actor=actor,
            trigger=f"scheduler:{job_name}",
        )
        if created:
            closed += 1
            changed = True
    if changed:
        session.commit()
    return {"checked": len(due), "closed": closed}


__all__ = ["expire_due_sessions", "SESSION_EXPIRY_JOB_NAME"]
