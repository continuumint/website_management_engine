# -*- coding: utf-8 -*-
"""Lead-handoff mutations (frozen contract): prepareLeadHandoff /
recordLeadHandoffOutcome / reconcileLeadHandoff (S2-2).

Guards: the confirmed session must be live, expired-token-free, and
owned by the acting principal (ownership holds for outcome recording
even after expiry, so a crashed worker can reconcile honestly); the
visitor never supplies tenant, connection, or session selectors. The
engines stores the payload fingerprint only — never the contact fields
(E-PII-01). Same key + same fingerprint replays idempotently; same key
+ changed payload is a structured CONFLICT (plan §6)."""
from __future__ import print_function

import hashlib
from typing import Any
from uuid import uuid4

import pendulum
from graphene import Boolean, Field, Int, Mutation, String
from graphene.types.generic import GenericScalar

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.engine_error import EngineErrorType, error_from_engine_error
from ..types.lead_handoff import LeadHandoffType
from ..utils.actors import actor_matches, authorize
from ..utils.crypto import hmac_payload, resolve_hmac_key
from ..utils.errors import (
    CONFLICT,
    FORBIDDEN,
    PENDING_RECONCILIATION,
    TENANT_SCOPE_INVALID,
    EngineError,
)
from .common import error_payload

OUTCOME_STATES = {
    "submitting": "Submitting",
    "received": "Received",
    "pending_reconciliation": "PendingReconciliation",
    "failed": "Failed",
    "prepared": "Prepared",
}


def _token_hash(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


class PrepareLeadHandoff(Mutation):
    lead_handoff = Field(LeadHandoffType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        token = String(required=True)
        consent_policy_version = String(required=True)
        # The exact confirmed form fields; fingerprinted and discarded.
        confirmed_payload = GenericScalar(required=True)
        # Optional: the original key on an exact retry.
        submission_key = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "PrepareLeadHandoff":
        try:
            actor = authorize(info, "prepareLeadHandoff")
            partition = actor["partition_key"]
            session = Config.db_session
            session_repo = get_repo("assistant_session")
            session_row = session_repo.get_by_token_hash(
                partition, _token_hash(str(kwargs["token"]))
            )
            if session_row is None:
                raise EngineError(
                    FORBIDDEN,
                    "no live bound session for this gateway principal",
                )
            if (
                session_row.status != "active"
                or _expired(session_row.expires_at)
            ):
                raise EngineError(
                    FORBIDDEN,
                    "the bound session is expired; require a new session",
                )
            if not actor_matches(actor, session_row.owner_principal):
                raise EngineError(
                    FORBIDDEN,
                    "session is not owned by the acting principal",
                )

            connection_repo = get_repo("marketing_connection")
            connection_row = connection_repo.get_active_for_site(
                partition, session_row.site_uuid
            )
            if connection_row is None:
                raise EngineError(
                    CONFLICT,
                    "no active Marketing connection recorded for this "
                    "site; handoff cannot be prepared",
                )
            tenant_repo = get_repo("tenant")
            tenant_row = tenant_repo.get_row_by_partition(partition)
            if tenant_row is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "no tenant provisioned for this gateway partition",
                )

            hmac_value = hmac_payload(
                resolve_hmac_key(
                    {
                        "hmac_secret_ref": getattr(
                            tenant_row, "hmac_secret_ref", None
                        )
                    }
                ),
                {
                    "consent_policy_version": str(
                        kwargs["consent_policy_version"]
                    ),
                    "confirmed_fields": kwargs["confirmed_payload"],
                    "config_version_uuid": session_row.config_version_uuid,
                },
            )
            if kwargs.get("submission_key"):
                submission_key = str(kwargs["submission_key"]).strip()
            else:
                submission_key = uuid4().hex

            handoff_repo = get_repo("lead_handoff")
            row, created = handoff_repo.prepare_handoff(
                session,
                partition_key=partition,
                site_uuid=session_row.site_uuid,
                session_uuid=session_row.session_uuid,
                marketing_connection_uuid=connection_row.connection_uuid,
                submission_key=submission_key,
                confirmed_payload_hmac=hmac_value,
                consent_policy_version=str(kwargs["consent_policy_version"]),
                actor=actor,
            )
            return PrepareLeadHandoff(
                lead_handoff=handoff_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return PrepareLeadHandoff(error=error_payload(exc))



def _expired(value: Any) -> bool:
    import datetime

    if hasattr(value, "in_timezone"):
        value = value.in_timezone("UTC")
    elif getattr(value, "tzinfo", None) is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return pendulum.now("UTC") > value


class RecordLeadHandoffOutcome(Mutation):
    lead_handoff = Field(LeadHandoffType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        handoff_uuid = String(required=True)
        outcome = String(required=True)
        remote_receipt_reference = String(required=False)
        expected_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RecordLeadHandoffOutcome":
        try:
            actor = authorize(info, "recordLeadHandoffOutcome")
            partition = actor["partition_key"]
            handoff_repo = get_repo("lead_handoff")
            handoff_row = handoff_repo.get(
                partition_key=partition,
                handoff_uuid=str(kwargs["handoff_uuid"]).strip(),
            )
            if handoff_row is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "lead handoff does not exist in this tenant partition",
                )
            _assert_outcome_ownership(actor, partition, handoff_row)

            outcome = str(kwargs["outcome"]).strip().lower()
            if outcome not in OUTCOME_STATES:
                raise EngineError(
                    CONFLICT,
                    f"unknown outcome {outcome!r}",
                )
            target_state = OUTCOME_STATES[outcome]
            receipt_reference = kwargs.get("remote_receipt_reference")
            if target_state == "Received" and not receipt_reference:
                raise EngineError(
                    CONFLICT,
                    "a durable remote receipt reference is required to "
                    "mark a handoff Received (plan §6)",
                )
            session = Config.db_session
            row, created = handoff_repo.record_outcome(
                session,
                partition_key=partition,
                handoff_uuid=handoff_row["handoff_uuid"],
                target_state=target_state,
                remote_receipt_reference=receipt_reference,
                actor=actor,
                expected_revision=kwargs.get("expected_revision"),
            )
            return RecordLeadHandoffOutcome(
                lead_handoff=handoff_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RecordLeadHandoffOutcome(error=error_payload(exc))


class ReconcileLeadHandoff(Mutation):
    lead_handoff = Field(LeadHandoffType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        handoff_uuid = String(required=True)
        # None (omitted): the lookup was inconclusive; the
        # outcome-unknown write stays pending (CLI exit code 4).
        receipt_found = Boolean(required=False)
        remote_receipt_reference = String(required=False)
        expected_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "ReconcileLeadHandoff":
        try:
            actor = authorize(info, "reconcileLeadHandoff")
            partition = actor["partition_key"]
            handoff_repo = get_repo("lead_handoff")
            handoff_row = handoff_repo.get(
                partition_key=partition,
                handoff_uuid=str(kwargs["handoff_uuid"]).strip(),
            )
            if handoff_row is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "lead handoff does not exist in this tenant partition",
                )
            _assert_outcome_ownership(actor, partition, handoff_row)
            if handoff_row["recovery_state"] != "PendingReconciliation":
                raise EngineError(
                    CONFLICT,
                    "reconciliation applies only to handoffs in "
                    "PendingReconciliation",
                    {"recovery_state": handoff_row["recovery_state"]},
                )

            receipt_found = kwargs.get("receipt_found")
            if receipt_found is None:
                # Nothing was established this round; the uncertain
                # write stays pending and the caller exits with code 4.
                return ReconcileLeadHandoff(
                    lead_handoff=None,
                    replayed=False,
                    error=error_from_engine_error(
                        EngineError(
                            PENDING_RECONCILIATION,
                            "reconciliation round established neither a "
                            "committed receipt nor an explicit absence; "
                            "the outcome-unknown write stays pending",
                        )
                    ),
                )
            receipt_reference = kwargs.get("remote_receipt_reference")
            if receipt_found and not receipt_reference:
                raise EngineError(
                    CONFLICT,
                    "a found receipt requires its remote reference",
                )
            session = Config.db_session
            row, created = handoff_repo.record_outcome(
                session,
                partition_key=partition,
                handoff_uuid=handoff_row["handoff_uuid"],
                target_state="Received" if receipt_found else "Failed",
                remote_receipt_reference=receipt_reference,
                actor=actor,
                expected_revision=kwargs.get("expected_revision"),
                trigger="reconcileLeadHandoff",
            )
            return ReconcileLeadHandoff(
                lead_handoff=handoff_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return ReconcileLeadHandoff(error=error_payload(exc))


def _assert_outcome_ownership(
    actor: dict, partition: str, handoff_row: dict
) -> None:
    """Outcome writes require ownership of the handoff's session."""
    session_row = get_repo("assistant_session").get(
        partition_key=partition, session_uuid=handoff_row["session_uuid"]
    )
    if session_row is None:
        raise EngineError(
            FORBIDDEN,
            "the handoff's session does not exist in this tenant "
            "partition",
        )
    if not actor_matches(actor, session_row.get("owner_principal")):
        raise EngineError(
            FORBIDDEN,
            "outcome writes require the acting principal to own the "
            "bound session",
        )


__all__ = [
    "PrepareLeadHandoff",
    "RecordLeadHandoffOutcome",
    "ReconcileLeadHandoff",
    "OUTCOME_STATES",
]
