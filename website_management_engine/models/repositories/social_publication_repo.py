# -*- coding: utf-8 -*-
"""SocialPublication repository (E-09, plan §7/§9): fenced publication
claims and their per-destination outcomes.

Fencing mirrors the E-06 deploy-run machinery: the plaintext fence
token ships exactly once at claim time and only its SHA-256 is stored;
every fenced call re-presents it (wrong token FORBIDDEN). Observations
are append-only rows (identical observation hash replays) and an
unknown outcome parks the publication in ``pending_reconciliation``
with the evidence stored verbatim — it never auto-marks the write
failed (E-OPS-01). Reconciliation is separate fenced work: a ``posted``
finding with a provider ref resolves the publication, while
``not-found`` and ``still-ambiguous`` record their finding as evidence
but keep the publication parked (absence cannot be proven, plan §9)."""
from __future__ import print_function

__author__ = "bibow"

import datetime
import hashlib
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..postgresql.approval_decision import ApprovalDecisionModel
from ..postgresql.social_publication import (
    RECONCILIATION_FINDINGS,
    SOCIAL_LEASE_SECONDS,
    SocialPublicationModel,
)
from ..postgresql.social_publication_observation import (
    SocialPublicationObservationModel,
)
from ...types.social import SocialPublicationListType, SocialPublicationType
from ...utils.crypto import content_hash, hmac_payload, resolve_hmac_key
from ...utils.errors import (
    CONFLICT,
    FORBIDDEN,
    INVALID_TRANSITION,
    TENANT_SCOPE_INVALID,
    EngineError,
)
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository
from .tenant_repo import TenantPGRepository

PUBLICATION_ACTIVE_STATUSES = ("running", "pending_reconciliation")
TERMINAL_STATUSES = ("posted", "failed")


def fence_token_hash(fence_token: str) -> str:
    """Store the token as SHA-256; plaintext ships exactly once."""
    return hashlib.sha256(str(fence_token).encode("utf-8")).hexdigest()


class SocialPublicationRepository(PGEntityRepository):
    model_class = SocialPublicationModel
    key_attribute = "publication_uuid"
    type_class = SocialPublicationType
    list_type_class = SocialPublicationListType
    list_field_name = "social_publication_list"
    entity_name = "social_publication"
    LIST_FILTERS = ("version_uuid", "draft_uuid", "site_uuid", "status")

    def require(self, partition_key: str, publication_uuid: str) -> Any:
        row = self._get_row(partition_key, publication_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"social publication {publication_uuid!r} does not exist "
                "in this tenant partition",
            )
        return row

    def _get_by_version_destination(
        self, partition_key: str, version_uuid: str, destination: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(SocialPublicationModel)
            .filter(
                SocialPublicationModel.partition_key == partition_key,
                SocialPublicationModel.version_uuid == version_uuid,
                SocialPublicationModel.destination == destination,
            )
            .first()
        )

    def require_approved_decision(
        self,
        partition_key: str,
        version_uuid: str,
        post_hash: str,
        destination: str,
    ) -> Optional[Any]:
        """The v0.3 decision surface binds (subject hash, destination):
        a publication may begin only against an approve decision whose
        subject_hash equals the frozen post hash AND whose destination
        equals the requested destination (plan §9)."""
        return (
            self._session()
            .query(ApprovalDecisionModel)
            .filter(
                ApprovalDecisionModel.partition_key == partition_key,
                ApprovalDecisionModel.subject_type == "social_post_version",
                ApprovalDecisionModel.subject_uuid == version_uuid,
                ApprovalDecisionModel.subject_hash == post_hash,
                ApprovalDecisionModel.action == "approve",
                ApprovalDecisionModel.destination == destination,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def begin_publication(
        self,
        session: Session,
        *,
        partition_key: str,
        version: Any,
        destination: str,
        actor: dict,
    ) -> Tuple[Any, bool, Optional[str]]:
        """Create the fenced claim (status running, new lease); the
        same (version, destination) retry replays the existing claim.
        Each destination gets its own independent row (E-SOC-01)."""
        existing = self._get_by_version_destination(
            partition_key, version.version_uuid, destination
        )
        if existing is not None:
            return existing, False, None
        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        publication_uuid = uuid4().hex
        fence_token = uuid4().hex + uuid4().hex
        row = SocialPublicationModel(
            partition_key=partition_key,
            publication_uuid=publication_uuid,
            version_uuid=version.version_uuid,
            draft_uuid=version.draft_uuid,
            site_uuid=version.site_uuid,
            destination=destination,
            platform=version.platform,
            post_hash=version.post_hash,
            status="running",
            provider_refs=[],
            fence_token_hash=fence_token_hash(fence_token),
            lease_seconds=SOCIAL_LEASE_SECONDS,
            lease_expires_at=now + datetime.timedelta(seconds=SOCIAL_LEASE_SECONDS),
            started_by=principal,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=version.site_uuid,
            entity_type="social_publication",
            entity_uuid=publication_uuid,
            from_state=None,
            to_state="running",
            trigger="beginSocialPublication",
            actor=actor,
            correlation_id=version.version_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=version.site_uuid,
            operation="social_publication.started",
            subject_type="social_publication",
            subject_uuid=publication_uuid,
            payload={
                "version_uuid": version.version_uuid,
                "post_hash": version.post_hash,
                "destination": destination,
            },
            actor=actor,
        )
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            if "uq_social_publication_destination" not in str(exc):
                raise
            existing = self._get_by_version_destination(
                partition_key, version.version_uuid, destination
            )
            if existing is not None:
                return existing, False, None
            raise
        return row, True, fence_token

    def check_fence(self, row: Any, fence_token: str) -> None:
        if row.fence_token_hash != fence_token_hash(fence_token):
            raise EngineError(
                FORBIDDEN,
                "the presented fence token does not match the current "
                "publication claim; the caller is not the fenced worker",
                {"publication_uuid": row.publication_uuid},
            )

    def _observation_replay(
        self, partition_key: str, publication_uuid: str, observation_hash: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(SocialPublicationObservationModel)
            .filter(
                SocialPublicationObservationModel.partition_key == partition_key,
                SocialPublicationObservationModel.publication_uuid == publication_uuid,
                SocialPublicationObservationModel.observation_hash == observation_hash,
            )
            .first()
        )

    def record_observation(
        self,
        session: Session,
        *,
        partition_key: str,
        publication_uuid: str,
        fence_token: str,
        result: str,
        provider_refs: list,
        observation: dict,
        signature: Optional[str],
        actor: dict,
    ) -> Tuple[Any, Any, bool]:
        """One fenced observation: verify the fence, then record the
        verdict. posted demands a durable provider ref; failed is an
        explicit failure; unknown parks the publication with the
        evidence stored verbatim (never an auto-failure)."""
        row = self.require(partition_key, publication_uuid)
        self.check_fence(row, fence_token)
        observation_hash = content_hash(observation)
        replayed = self._observation_replay(
            partition_key, publication_uuid, observation_hash
        )
        if replayed is not None:
            return row, replayed, False
        tenant_row = TenantPGRepository().get_row_by_partition(partition_key)
        if signature:
            if tenant_row is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "no tenant provisioned for this gateway partition",
                )
            expected = hmac_payload(
                resolve_hmac_key(
                    {"hmac_secret_ref": getattr(tenant_row, "hmac_secret_ref", None)}
                ),
                observation,
            )
            if expected != str(signature).strip().lower():
                raise EngineError(
                    FORBIDDEN,
                    "publication observation signature does not verify "
                    "against the tenant HMAC secret reference; the "
                    "observation is refused, never stored",
                )
        if row.status in TERMINAL_STATUSES:
            raise EngineError(
                INVALID_TRANSITION,
                f"publication {publication_uuid!r} is {row.status}; no "
                "further observations attach to a terminal publication",
                {"status": row.status},
            )
        if row.status == "pending_reconciliation":
            raise EngineError(
                CONFLICT,
                "publication %r is pending reconciliation; recording "
                "another fenced attempt requires the reconciliation "
                "path, not a blind retry" % publication_uuid,
            )
        if result == "posted" and not provider_refs:
            raise EngineError(
                CONFLICT,
                "a posted publication verdict requires at least one "
                "durable provider reference (the proof it was written)",
            )
        merged_refs = list(provider_refs or [])
        now = datetime.datetime.now(datetime.timezone.utc)
        from_state = row.status
        if result == "posted":
            row.status = "posted"
            row.outcome = "posted"
            row.provider_refs = sorted(set(row.provider_refs or []) | set(merged_refs))
            row.completed_at = now
        elif result == "failed":
            row.status = "failed"
            row.outcome = "failed"
            row.observation_evidence = observation
            row.completed_at = now
        else:
            # Not a failure: the write's fate is genuinely unresolved.
            row.status = "pending_reconciliation"
            row.outcome = None
            row.observation_evidence = observation
        observation_uuid = uuid4().hex
        obs_row = SocialPublicationObservationModel(
            partition_key=partition_key,
            observation_uuid=observation_uuid,
            publication_uuid=publication_uuid,
            site_uuid=row.site_uuid,
            result=result,
            provider_refs=merged_refs,
            observation=observation,
            observation_hash=observation_hash,
            signature=str(signature) if signature else None,
            recorded_by=actor["principal"],
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(obs_row)
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = now
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            entity_type="social_publication",
            entity_uuid=publication_uuid,
            from_state=from_state,
            to_state=row.status,
            trigger="recordSocialPublicationObservation",
            actor=actor,
            correlation_id=row.version_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            operation=f"social_publication.{row.status}",
            subject_type="social_publication",
            subject_uuid=publication_uuid,
            payload={
                "version_uuid": row.version_uuid,
                "destination": row.destination,
                "result": result,
                "observation_hash": observation_hash,
            },
            actor=actor,
        )
        session.commit()
        return row, obs_row, True

    def reconcile(
        self,
        session: Session,
        *,
        partition_key: str,
        publication_uuid: str,
        fence_token: str,
        finding: str,
        provider_refs: list,
        evidence: Optional[dict],
        actor: dict,
    ) -> Any:
        """Fenced reconciliation of a parked publication. ``posted``
        with a provider ref resolves to posted (reconciliation
        complete); ``not-found`` and ``still-ambiguous`` record their
        finding as evidence but keep the publication parked — absence
        cannot be proven, and the engine never silently retries."""
        row = self.require(partition_key, publication_uuid)
        self.check_fence(row, fence_token)
        if row.status == "pending_reconciliation":
            if finding == "posted":
                if not provider_refs:
                    raise EngineError(
                        CONFLICT,
                        "a posted reconciliation finding requires at "
                        "least one durable provider reference",
                    )
                now = datetime.datetime.now(datetime.timezone.utc)
                row.status = "posted"
                row.outcome = "posted"
                row.provider_refs = sorted(
                    set(row.provider_refs or []) | set(provider_refs)
                )
                row.completed_at = now
                row.reconciliation = {
                    "finding": finding,
                    "provider_refs": list(provider_refs),
                    "evidence": evidence,
                    "reconciled_by": actor["principal"],
                    "reconciled_at": now.isoformat(),
                    "complete": True,
                }
                to_state = "posted"
            else:
                row.reconciliation = {
                    "finding": finding,
                    "provider_refs": list(provider_refs or []),
                    "evidence": evidence,
                    "reconciled_by": actor["principal"],
                    "reconciled_at": datetime.datetime.now(
                        datetime.timezone.utc
                    ).isoformat(),
                    "complete": False,
                }
                to_state = "pending_reconciliation"
        else:
            raise EngineError(
                CONFLICT,
                f"publication {publication_uuid!r} is {row.status}; "
                "reconciliation applies to pending_reconciliation "
                "publications only",
                {"status": row.status},
            )
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = datetime.datetime.now(datetime.timezone.utc)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            entity_type="social_publication",
            entity_uuid=publication_uuid,
            from_state="pending_reconciliation",
            to_state=to_state,
            trigger="reconcileSocialPublication",
            actor=actor,
            correlation_id=row.version_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            operation=f"social_publication.reconciled.{finding}",
            subject_type="social_publication",
            subject_uuid=publication_uuid,
            payload={
                "version_uuid": row.version_uuid,
                "destination": row.destination,
                "finding": finding,
            },
            actor=actor,
        )
        session.commit()
        return row


__all__ = [
    "SocialPublicationRepository",
    "RECONCILIATION_FINDINGS",
    "fence_token_hash",
]
