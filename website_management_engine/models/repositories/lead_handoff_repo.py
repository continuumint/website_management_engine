# -*- coding: utf-8 -*-
"""LeadHandoff repository (S2-2): prepared handoff records and recovery
outcomes (plan §7 / E-LEAD-01, E-LEAD-02).

Idempotency contract: the same submission_key with the same confirmed
payload replay idempotently; the same key with a different payload
conflicts (E-LEAD-01). Every state change appends its audit transition
and outbox event inside one transaction commit.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from ..postgresql.base import prefixed_index

from ..postgresql.lead_handoff import LeadHandoffModel
from ...types.lead_handoff import LeadHandoffListType, LeadHandoffType
from ...utils.errors import (
    CONFLICT,
    PENDING_RECONCILIATION,
    STALE_SUBJECT,
    EngineError,
)
from ...utils.lifecycle import HANDOFF_ALLOWED, assert_transition
from ...utils.actors import actor_matches
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository


class LeadHandoffPGRepository(PGEntityRepository):
    model_class = LeadHandoffModel
    key_attribute = "handoff_uuid"
    type_class = LeadHandoffType
    list_type_class = LeadHandoffListType
    list_field_name = "lead_handoff_list"
    entity_name = "lead_handoff"
    LIST_FILTERS = (
        "session_uuid",
        "site_uuid",
        "recovery_state",
        "marketing_connection_uuid",
    )
    order_column = "created_at"

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def get_by_submission_key(
        self,
        partition_key: str,
        marketing_connection_uuid: str,
        submission_key: str,
    ) -> Optional[Any]:
        return (
            self._session()
            .query(LeadHandoffModel)
            .filter(
                LeadHandoffModel.partition_key == partition_key,
                LeadHandoffModel.marketing_connection_uuid
                == marketing_connection_uuid,
                LeadHandoffModel.submission_key == submission_key,
            )
            .first()
        )

    # ------------------------------------------------------------------
    def count_by_state(
        self,
        *,
        partition_key: Optional[str] = None,
        site_uuid: Optional[str] = None,
        recovery_state: Optional[str] = None,
    ) -> int:
        """Operator-health aggregate: handoffs in one recovery state."""
        query = self._session().query(LeadHandoffModel)
        if partition_key:
            query = query.filter(
                LeadHandoffModel.partition_key == partition_key
            )
        if site_uuid:
            query = query.filter(LeadHandoffModel.site_uuid == site_uuid)
        if recovery_state:
            query = query.filter(
                LeadHandoffModel.recovery_state == recovery_state
            )
        return query.count()

    def list_by_state(
        self,
        *,
        recovery_state: str,
        limit: Optional[int] = None,
    ):
        """Rows in one recovery state inside the session's RLS scope
        (job input; on PostgreSQL the scheduler sets ``app.tenant_id``
        first — a job never sweeps across tenants)."""
        query = (
            self._session()
            .query(LeadHandoffModel)
            .filter(LeadHandoffModel.recovery_state == recovery_state)
            .order_by(LeadHandoffModel.created_at.asc())
        )
        if limit is not None:
            query = query.limit(int(limit))
        return query.all()

    def list_terminal_before(
        self,
        *,
        recovery_state: str,
        older_than,
        limit: Optional[int] = None,
    ):
        """Rows in one state last updated before ``older_than``."""
        query = (
            self._session()
            .query(LeadHandoffModel)
            .filter(
                LeadHandoffModel.recovery_state == recovery_state,
                LeadHandoffModel.updated_at < older_than,
            )
            .order_by(LeadHandoffModel.created_at.asc())
        )
        if limit is not None:
            query = query.limit(int(limit))
        return query.all()

    def _row_to_dict(self, row: Any) -> Optional[dict]:
        from ..postgresql.base import normalize_row

        return normalize_row(row)

    # Writes
    # ------------------------------------------------------------------

    def insert_update(self, info: Any, **kwargs: Any) -> None:
        raise ValueError(
            "LeadHandoff rows are engine-managed; use prepare_handoff / "
            "record_outcome / reconcile, which commit the domain row, "
            "the audit transition and the outbox event atomically."
        )

    def prepare_handoff(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        session_uuid: str,
        marketing_connection_uuid: str,
        submission_key: Optional[str],
        confirmed_payload_hmac: str,
        consent_policy_version: str,
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Insert a Prepared handoff; commit once with audit + outbox.

        Returns ``(row, created)``. A same-key same-HMAC retry returns
        the existing row without re-appending audit rows; the payload
        conflict is raised by the caller before entering here.
        """
        existing = (
            self.get_by_submission_key(
                partition_key, marketing_connection_uuid, submission_key
            )
            if submission_key
            else None
        )
        if existing is not None:
            if existing.confirmed_payload_hmac != confirmed_payload_hmac:
                raise EngineError(
                    CONFLICT,
                    "submission_key was reused with a changed confirmed "
                    "payload; require a new visitor review instead of "
                    "reconstructing payload fields (plan §6)",
                    {"submission_key": submission_key},
                )
            return existing, False

        now = datetime.datetime.now(datetime.timezone.utc)
        handoff_uuid = uuid4().hex
        row = LeadHandoffModel(
            partition_key=partition_key,
            handoff_uuid=handoff_uuid,
            session_uuid=session_uuid,
            site_uuid=site_uuid,
            marketing_connection_uuid=marketing_connection_uuid,
            submission_key=submission_key,
            confirmed_payload_hmac=confirmed_payload_hmac,
            consent_policy_version=consent_policy_version,
            remote_receipt_reference=None,
            recovery_state="Prepared",
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)

        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            entity_type="lead_handoff",
            entity_uuid=handoff_uuid,
            from_state=None,
            to_state="Prepared",
            trigger="prepareLeadHandoff",
            actor=actor,
            correlation_id=handoff_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            operation="lead_handoff.prepared",
            subject_type="lead_handoff",
            subject_uuid=handoff_uuid,
            payload=_handoff_payload(row),
            actor=actor,
        )
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            if _submission_key_constraint() not in str(exc):
                raise
            # A concurrent request won the same-key insert inside
            # wme_uq_handoff_submission_key. The winner's row is
            # committed, so converge on the domain contract instead of
            # leaking a raw fault: same fingerprint replays
            # idempotently, a changed payload is a structured CONFLICT.
            existing = self.get_by_submission_key(
                partition_key, marketing_connection_uuid, submission_key
            )
            if existing is not None:
                if existing.confirmed_payload_hmac == confirmed_payload_hmac:
                    return existing, False
                raise EngineError(
                    CONFLICT,
                    "submission_key was reused with a changed confirmed "
                    "payload; require a new visitor review instead of "
                    "reconstructing payload fields (plan §6)",
                    {"submission_key": submission_key},
                ) from exc
            raise EngineError(
                CONFLICT,
                "submission_key %r raced a same-key request whose row is "
                "not visible under this transaction's RLS scope "
                "(%s); retry after confirming the tenant context"
                % (submission_key, _submission_key_constraint()),
                {"submission_key": submission_key},
            ) from exc
        return row, True

    def record_outcome(
        self,
        session: Session,
        *,
        partition_key: str,
        handoff_uuid: str,
        target_state: str,
        remote_receipt_reference: Optional[str],
        actor: dict,
        expected_revision: Optional[int] = None,
        trigger: str = "recordLeadHandoffOutcome",
    ) -> Tuple[Any, bool]:
        """Apply one guarded transition; idempotent same-state replays."""
        row = self._get_row(partition_key, handoff_uuid)
        if row is None:
            raise EngineError(
                STALE_SUBJECT,
                f"lead handoff {handoff_uuid!r} does not exist in this "
                "tenant partition",
            )
        if expected_revision is not None and int(expected_revision) != int(
            row.revision or 0
        ):
            raise EngineError(
                STALE_SUBJECT,
                f"lead handoff {handoff_uuid!r} changed since it was read "
                f"(expected revision {expected_revision}, found "
                f"{row.revision})",
                {"handoff_uuid": handoff_uuid},
            )
        previous = row.recovery_state
        if target_state == previous:
            return row, False

        assert_transition(
            HANDOFF_ALLOWED, previous, target_state, "lead handoff"
        )
        if target_state in ("Received", "PendingReconciliation"):
            row.remote_receipt_reference = (
                remote_receipt_reference or row.remote_receipt_reference
            )
        row.recovery_state = target_state
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = datetime.datetime.now(datetime.timezone.utc)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            entity_type="lead_handoff",
            entity_uuid=handoff_uuid,
            from_state=previous,
            to_state=target_state,
            trigger=trigger,
            actor=actor,
            correlation_id=handoff_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            operation=f"lead_handoff.{target_state}",
            subject_type="lead_handoff",
            subject_uuid=handoff_uuid,
            payload=_handoff_payload(row),
            actor=actor,
        )
        session.commit()
        return row, True


def _handoff_payload(row: Any) -> dict:
    return {
        "handoff_uuid": row.handoff_uuid,
        "submission_key": row.submission_key,
        "session_uuid": row.session_uuid,
        "marketing_connection_uuid": row.marketing_connection_uuid,
        "recovery_state": row.recovery_state,
        "remote_receipt_reference": row.remote_receipt_reference,
        "consent_policy_version": row.consent_policy_version,
    }


__all__ = ["LeadHandoffPGRepository"]


def _submission_key_constraint() -> str:
    return prefixed_index("uq_handoff_submission_key")


