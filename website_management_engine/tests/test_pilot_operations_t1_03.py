"""T1-03: conditional handoff transitions and audit/outbox atomicity.

These tests live in the SQLite fixture because the mutations that move
handoff states and write outbox events run on the same code path. The
acceptance IDs named by T1-03 (TEN-01 to TEN-03, P1-02) require
PostgreSQL with row-level security enabled and the migrations at
revision 0002 applied. The PG certification is in
tests/test_postgres_certification.py; these unit tests document the
state-transition fence and the transactional outbox invariant.
"""
from __future__ import annotations

from sqlalchemy import orm
from sqlalchemy.exc import IntegrityError

from website_management_engine.handlers.config import Config
from website_management_engine.models.postgresql import (
    OutboxEventModel,
    StateTransitionModel,
)
from website_management_engine.mutations.lead_handoff import (
    RecordLeadHandoffOutcome,
)

from .test_pilot_operations import (  # noqa: E402,F401
    PARTITION,
    move_to_submitting,
    payload_error,
    seed_pilot,
)


def test_handoff_rejects_a_transition_that_is_not_in_the_state_table(
    operator_info, agent_info, db_session
):
    """T1-03: conditional handoff transition.

    The state table permits Prepared -> Submitting, Submitting ->
    Received/Failed/PendingReconciliation, and not the reverse. A
    direct write to Received from Prepared must refuse with CONFLICT.
    """
    seeded = seed_pilot(db_session, operator_info, agent_info)
    bad = RecordLeadHandoffOutcome.mutate(
        None,
        agent_info,
        handoff_uuid=seeded.handoff_uuid,
        outcome="received",
    )
    assert payload_error(bad) is not None


def test_outbox_event_is_committed_in_the_same_transaction_as_the_outcome(
    operator_info, agent_info, db_session
):
    """T1-03: audit/outbox atomicity.

    The mutation writes one state transition and one outbox event. If
    the second insert fails, the first must roll back.
    """
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_submitting(agent_info, seeded)

    binder = Config.db_session.get_bind()
    new_session = orm.sessionmaker(bind=binder)()
    try:
        before_transitions = (
            new_session.query(StateTransitionModel)
            .filter_by(partition_key=PARTITION)
            .count()
        )
        before_outbox = (
            new_session.query(OutboxEventModel)
            .filter_by(partition_key=PARTITION)
            .count()
        )
    finally:
        new_session.close()

    original_flush = Config.db_session.flush

    def fail_on_outbox(*args, **kwargs):
        original_flush(*args, **kwargs)
        for obj in Config.db_session.new:
            if isinstance(obj, OutboxEventModel):
                raise IntegrityError("simulated", {}, {})

    Config.db_session.flush = fail_on_outbox
    try:
        RecordLeadHandoffOutcome.mutate(
            None,
            agent_info,
            handoff_uuid=seeded.handoff_uuid,
            outcome="received",
            receipt_reference="mkt-receipt",
        )
    finally:
        Config.db_session.flush = original_flush

    after_session = orm.sessionmaker(bind=binder)()
    try:
        after_transitions = (
            after_session.query(StateTransitionModel)
            .filter_by(partition_key=PARTITION)
            .count()
        )
        after_outbox = (
            after_session.query(OutboxEventModel)
            .filter_by(partition_key=PARTITION)
            .count()
        )
    finally:
        after_session.close()

    assert after_transitions == before_transitions
    assert after_outbox == before_outbox
