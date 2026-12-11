# -*- coding: utf-8 -*-
"""recordContentDecision (frozen contract): the human-review decision
surface (E-05, plan §5/§7).

Guards, in order: agent or scheduler principals are rejected
structurally, even with a misleading human role; a caller-supplied
approved_by is rejected because the acting principal is the only
decision authority; the presented subject hash must still match the
hash the request pinned (edits invalidate affected authorization) and
the CAS revision must match, both STALE_SUBJECT. The decision records
the server-derived human actor and binds the exact subject version
hash."""
from __future__ import print_function

from typing import Any

from graphene import Field, Int, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.decision_request import ApprovalDecisionType, DecisionRequestType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import FORBIDDEN, EngineError
from ..utils.rls import set_rls_context
from .common import error_payload

DECISION_ACTIONS = ("approve", "reject")


class RecordContentDecision(Mutation):
    decision_request = Field(DecisionRequestType)
    decision = Field(ApprovalDecisionType)
    error = Field(EngineErrorType)

    class Arguments:
        request_uuid = String(required=True)
        action = String(required=True)
        destination = String(required=False)
        subject_hash = String(required=True)
        expected_revision = Int(required=False)
        # Accepted as an argument only so the guard can reject it:
        # authority is the gateway principal, never a claimed name.
        approved_by = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RecordContentDecision":
        try:
            actor = authorize(info, "recordContentDecision")
            if kwargs.get("approved_by"):
                raise EngineError(
                    FORBIDDEN,
                    "approved_by is not accepted; the decision authority "
                    "is the authenticated gateway principal "
                    f"{actor['principal']!r}",
                )
            action = str(kwargs["action"]).strip()
            if action not in DECISION_ACTIONS:
                raise EngineError(
                    FORBIDDEN,
                    f"decision action must be one of {DECISION_ACTIONS}; "
                    f"got {action!r}",
                )
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            request_row, decision_row, created = get_repo(
                "decision_request"
            ).record_decision(
                session,
                partition_key=partition,
                request_uuid=str(kwargs["request_uuid"]),
                action=action,
                destination=kwargs.get("destination"),
                subject_hash=str(kwargs["subject_hash"]),
                actor=actor,
                expected_revision=kwargs.get("expected_revision"),
            )
            return RecordContentDecision(
                decision_request=get_repo("decision_request").get_type(
                    info, request_row
                ),
                decision=get_repo("approval_decision").get_type(
                    info, decision_row
                ),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RecordContentDecision(error=error_payload(exc))


__all__ = ["RecordContentDecision"]
