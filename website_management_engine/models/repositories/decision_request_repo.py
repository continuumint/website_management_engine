# -*- coding: utf-8 -*-
"""DecisionRequest repository (E-05 human review): pending review
requests over exact content subjects, plus the guarded decision write.

``record_decision`` runs in the caller's transaction and issues the
single commit: the approval decision row, the human-action audit row,
the request status flip, the audit transition and the outbox event.
Agent principals never reach this path: the mutation guard rejects
them before ``record_decision`` is entered."""
from __future__ import print_function

import datetime
from typing import Optional
from uuid import uuid4

from sqlalchemy import update

from ..postgresql.approval_decision import ApprovalDecisionModel
from ..postgresql.decision_request import DecisionRequestModel
from ...types.decision_request import (
    DecisionRequestListType,
    DecisionRequestType,
)
from ...utils.errors import (
    CONFLICT,
    STALE_SUBJECT,
    TENANT_SCOPE_INVALID,
    EngineError,
)
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository


class DecisionRequestPGRepository(PGEntityRepository):
    model_class = DecisionRequestModel
    key_attribute = "request_uuid"
    type_class = DecisionRequestType
    list_type_class = DecisionRequestListType
    list_field_name = "decision_request_list"
    entity_name = "decision_request"
    LIST_FILTERS = ("status", "subject_type", "subject_uuid", "request_type")

    def require(self, partition_key: str, request_uuid: str):
        row = self._get_row(partition_key, request_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"decision request {request_uuid!r} does not exist in "
                "this tenant partition",
            )
        return row

    def find_pending_for_subject(
        self,
        partition_key: str,
        subject_type: str,
        subject_uuid: str,
    ):
        return (
            self._session()
            .query(DecisionRequestModel)
            .filter(
                DecisionRequestModel.partition_key == partition_key,
                DecisionRequestModel.subject_type == subject_type,
                DecisionRequestModel.subject_uuid == subject_uuid,
                DecisionRequestModel.status == "pending",
            )
            .first()
        )

    def submit_request(
        self,
        session,
        *,
        partition_key: str,
        site_uuid: str,
        subject_type: str,
        subject_uuid: str,
        subject_hash: str,
        request_type: str,
        actor: dict,
    ):
        """Create one pending review request inside the caller's
        transaction. A still-pending request over the same subject
        replays instead of duplicating."""
        pending = self.find_pending_for_subject(
            partition_key, subject_type, subject_uuid
        )
        if pending is not None:
            return pending, True
        now = datetime.datetime.now(datetime.timezone.utc)
        row = DecisionRequestModel(
            partition_key=partition_key,
            request_uuid=uuid4().hex,
            site_uuid=site_uuid,
            subject_type=subject_type,
            subject_uuid=subject_uuid,
            subject_hash=subject_hash,
            request_type=request_type,
            requested_by=actor["principal"],
            status="pending",
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            operation="decision_request.opened",
            subject_type="decision_request",
            subject_uuid=row.request_uuid,
            payload={
                "subject_type": subject_type,
                "subject_uuid": subject_uuid,
                "subject_hash": subject_hash,
                "request_type": request_type,
                "requested_by": actor["principal"],
            },
            actor=actor,
        )
        return row, False

    def record_decision(
        self,
        session,
        *,
        partition_key: str,
        request_uuid: str,
        action: str,
        destination: Optional[str],
        subject_hash: str,
        actor: dict,
        expected_revision: Optional[int] = None,
    ):
        """Record one human decision bound to the exact subject hash.

        The acting principal arrives from the gateway-derived actor
        (never an argument). Subject-hash and CAS mismatches raise
        STALE_SUBJECT; an already-decided request conflicts. The
        pending-to-decided flip is one conditional UPDATE on the request
        row, pinned to the revision read here, so two decisions that
        arrive together cannot both be written: the one that matches no
        row re-reads the request and raises CONFLICT (another decision
        was recorded) or STALE_SUBJECT (the revision moved)."""
        request = self.require(partition_key, request_uuid)
        if request.status != "pending":
            raise EngineError(
                CONFLICT,
                f"decision request {request_uuid!r} is not pending "
                f"(status {request.status})",
                {"status": request.status},
            )
        if expected_revision is not None and int(expected_revision) != int(
            request.revision or 0
        ):
            raise EngineError(
                STALE_SUBJECT,
                f"decision request {request_uuid!r} changed since it was "
                f"read (expected revision {expected_revision}, found "
                f"{request.revision})",
                {"request_uuid": request_uuid},
            )
        if subject_hash != request.subject_hash:
            raise EngineError(
                STALE_SUBJECT,
                "the presented subject hash no longer matches the "
                "requested subject; the subject changed since the "
                "review was requested",
                {"subject_uuid": request.subject_uuid},
            )

        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        read_revision = int(request.revision or 0)
        decision_uuid = uuid4().hex
        flipped = session.execute(
            update(DecisionRequestModel)
            .where(
                DecisionRequestModel.partition_key == partition_key,
                DecisionRequestModel.request_uuid == request_uuid,
                DecisionRequestModel.status == "pending",
                DecisionRequestModel.revision == read_revision,
            )
            .values(
                status="decided",
                resolved_decision_uuid=decision_uuid,
                revision=read_revision + 1,
                updated_by=principal,
                updated_at=now,
            )
        )
        if flipped.rowcount != 1:
            session.expire(request)
            current = self.require(partition_key, request_uuid)
            if current.status != "pending":
                raise EngineError(
                    CONFLICT,
                    f"decision request {request_uuid!r} was decided while "
                    f"this decision was in flight (status {current.status})",
                    {"status": current.status},
                )
            raise EngineError(
                STALE_SUBJECT,
                f"decision request {request_uuid!r} changed since it was "
                f"read (expected revision {read_revision}, found "
                f"{current.revision})",
                {"request_uuid": request_uuid},
            )
        decision = ApprovalDecisionModel(
            partition_key=partition_key,
            decision_uuid=decision_uuid,
            site_uuid=request.site_uuid,
            request_uuid=request_uuid,
            subject_type=request.subject_type,
            subject_uuid=request.subject_uuid,
            subject_hash=request.subject_hash,
            action=action,
            destination=destination,
            decided_by=principal,
            actor_kind=actor.get("kind", "person"),
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(decision)

        from .human_action_repo import HumanActionPGRepository

        HumanActionPGRepository().append_action(
            session,
            partition_key=partition_key,
            site_uuid=request.site_uuid,
            action_type="content_decision",
            subject_type=request.subject_type,
            subject_uuid=request.subject_uuid,
            subject_hash=request.subject_hash,
            actor=actor,
            details={
                "request_uuid": request_uuid,
                "action": action,
                "destination": destination,
                "request_type": request.request_type,
            },
        )
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=request.site_uuid,
            entity_type="decision_request",
            entity_uuid=request_uuid,
            from_state="pending",
            to_state="decided",
            trigger="recordContentDecision",
            actor=actor,
            correlation_id=request.subject_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=request.site_uuid,
            operation="decision_request.decided",
            subject_type="content_version",
            subject_uuid=request.subject_uuid,
            payload={
                "request_uuid": request_uuid,
                "decision_uuid": decision.decision_uuid,
                "subject_hash": request.subject_hash,
                "action": action,
                "destination": destination,
                "decided_by": principal,
            },
            actor=actor,
        )
        session.commit()
        return request, decision, True


__all__ = ["DecisionRequestPGRepository"]
