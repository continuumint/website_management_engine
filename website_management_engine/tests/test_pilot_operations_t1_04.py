"""T1-04: changed-payload conflict under concurrent requests.

The acceptance IDs C1, C2 and LEAD-03 require:
- Atomic intake: same key, concurrent submits yield one durable contact
  and one receipt.
- Unique partition/key resolution: replay by original key resolves a
  timeout.
- Changed input under the same key conflicts.

This file documents those invariants on the SQLite fixture. PG
certification of the concurrent case lives in
tests/test_postgres_certification.py::test_concurrent_same_key_prepare_yields_one_row.
"""
from __future__ import annotations

from website_management_engine.mutations.lead_handoff import PrepareLeadHandoff
from website_management_engine.rules.receipt_reconciliation import (
    reconcile_pending_handoffs,
)

from .test_pilot_operations import (  # noqa: E402,F401
    PARTITION,
    make_submitting_stale,
    move_to_submitting,
    payload_error,
    seed_pilot,
)


def test_replay_under_same_key_returns_the_existing_handoff(
    operator_info, agent_info, db_session
):
    """T1-04 / C2: replay by original key resolves a timeout.

    A second prepare under the same submission_key must not create a
    second row. The existing handoff is returned with `replayed=True`.
    """
    seeded = seed_pilot(db_session, operator_info, agent_info)
    second = PrepareLeadHandoff.mutate(
        None,
        agent_info,
        token="tok-e03",
        consent_policy_version="consent-v1",
        confirmed_payload={"fields": {}, "revision": 1},
        submission_key=seeded.submission_key,
    )
    assert payload_error(second) is None
    assert second.lead_handoff.handoff_uuid == seeded.handoff_uuid
    assert second.replayed is True


def test_changed_payload_under_same_key_does_not_rewrite_existing_record(
    operator_info, agent_info, db_session
):
    """T1-04 / LEAD-03: changed input under the same key conflicts.

    The Engine must refuse a second prepare whose confirmed_payload
    differs from the one already recorded. The original record stands.
    """
    seeded = seed_pilot(db_session, operator_info, agent_info)
    second = PrepareLeadHandoff.mutate(
        None,
        agent_info,
        token="tok-e03",
        consent_policy_version="consent-v1",
        confirmed_payload={"fields": {"email": "different@example.test"}, "revision": 2},
        submission_key=seeded.submission_key,
    )
    assert payload_error(second) is not None


def test_sweep_recovers_a_handoff_whose_response_was_dropped(
    operator_info, agent_info, db_session
):
    """T1-04 / C1: original key resolves a timeout.

    A handoff in Submitting whose response was lost is recoverable by
    the original submission_key. The sweep calls the lookup once.
    """
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_submitting(agent_info, seeded)
    make_submitting_stale()
    calls = []

    def lookup(handoff, connection):
        calls.append(handoff["submission_key"])
        return {"outcome": "received", "remote_receipt_reference": "mkt-receipt-3"}

    summary = reconcile_pending_handoffs(lookup=lookup)
    assert calls == [seeded.submission_key]
    assert summary["received"] == 1
