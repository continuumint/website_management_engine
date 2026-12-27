# -*- coding: utf-8 -*-
"""Receipt reconciliation sweep (S3-2): `receipt-reconciliation`.

Plan §6 / architecture §21.1: reconciliation looks up the mapped
tenant receipt by the ORIGINAL submission key and records ``Received``
or ``Failed``/``PendingReconciliation`` honestly. A key is never
re-minted on reconnect — the sweep reads the stored ``submission_key``
and writes no new one.

The Marketing-side certified receipt lookup is the E-03 exit gate
(S0-4 register). Until it is certified, the lookup MUST be injected by
the caller (fixture receipts in tests / the certified transport in
production). Without a lookup the sweep is an honest no-op: it reports
what it reviewed and changes nothing — it never invents outcomes.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..utils.errors import CONFLICT, EngineError
from . import DEFAULT_SUBMITTING_STALE_SECONDS, scheduler_actor

RECEIPT_RECONCILIATION_JOB_NAME = "receipt-reconciliation"

_VERDICT_STATES = {
    "received": "Received",
    "failed": "Failed",
    "pending": "PendingReconciliation",
}


def _normalize_verdict(verdict: Any) -> str:
    """Normalize a lookup verdict to its LeadHandoff target state."""
    if isinstance(verdict, dict):
        return _normalize_verdict(verdict.get("outcome"))
    state = _VERDICT_STATES.get(str(verdict or "").strip().lower())
    if state is None:
        raise EngineError(
            CONFLICT,
            f"receipt lookup returned an unrecognized verdict {verdict!r}; "
            "the sweep records only received / failed / pending honestly",
        )
    return state


def _receipt_reference(verdict: Any) -> Optional[str]:
    """Optional durable receipt reference carried by a dict verdict."""
    if isinstance(verdict, dict):
        return verdict.get("remote_receipt_reference") or None
    return None


def reconcile_pending_handoffs(
    session=None,
    *,
    now=None,
    limit=None,
    lookup=None,
    submitting_stale_after=None,
    job_name=RECEIPT_RECONCILIATION_JOB_NAME,
):
    """Sweep PendingReconciliation handoffs and stale Submitting handoffs.
    An inconclusive lookup parks a stale Submitting handoff in
    PendingReconciliation.

    ``lookup``: `callable(handoff_row, connection_row) -> verdict`,
    where a verdict is the string ``received`` / ``failed`` /
    ``pending`` or a dict ``{"outcome": ..., "remote_receipt_reference":
    ...}``. ``received`` requires a durable receipt reference — the
    same rule the recordLeadHandoffOutcome mutation enforces (plan §6).

    Returns ``{"reviewed": N, "received": a, "failed": b,
    "still_pending": c, "stale_submitting": d}``. The no-lookup
    default changes nothing.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    stale_after = (
        DEFAULT_SUBMITTING_STALE_SECONDS
        if submitting_stale_after is None
        else int(submitting_stale_after)
    )
    session = session if session is not None else Config.db_session
    handoff_repo = get_repo("lead_handoff")
    connection_repo = get_repo("marketing_connection")
    pending = handoff_repo.list_by_state(
        recovery_state="PendingReconciliation", limit=limit
    )
    stale = handoff_repo.list_terminal_before(
        recovery_state="Submitting",
        older_than=now - datetime.timedelta(seconds=stale_after),
        limit=limit,
    )
    result = {
        "reviewed": len(pending) + len(stale),
        "received": 0,
        "failed": 0,
        "still_pending": 0,
        "stale_submitting": len(stale),
    }
    if not pending and not stale:
        return result
    if lookup is None:
        # Uncertified lookup (E-03 exit gate): report, change nothing.
        result["still_pending"] = result["reviewed"]
        return result
    actor = scheduler_actor(job_name)
    committed = False
    for row in list(pending) + list(stale):
        handoff = handoff_repo._row_to_dict(row)
        connection = connection_repo._row_to_dict(
            connection_repo._get_row(
                row.partition_key, row.marketing_connection_uuid
            )
        )
        verdict = lookup(handoff, connection)
        target_state = _normalize_verdict(verdict)
        if target_state == "PendingReconciliation":
            result["still_pending"] += 1
            if row.recovery_state == "PendingReconciliation":
                continue
        receipt_reference = _receipt_reference(verdict)
        if target_state == "Received" and not receipt_reference:
            raise EngineError(
                CONFLICT,
                "a found receipt requires its remote reference "
                "(plan §6)",
            )
        handoff_repo.record_outcome(
            session,
            partition_key=row.partition_key,
            handoff_uuid=row.handoff_uuid,
            target_state=target_state,
            remote_receipt_reference=receipt_reference,
            actor=actor,
            trigger=f"scheduler:{job_name}",
        )
        if target_state == "Received":
            result["received"] += 1
        elif target_state == "Failed":
            result["failed"] += 1
        committed = True
    if committed:
        session.commit()
    return result


__all__ = ["reconcile_pending_handoffs", "RECEIPT_RECONCILIATION_JOB_NAME"]
