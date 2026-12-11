# -*- coding: utf-8 -*-
"""DeployRun repository (E-06, plan §7): fenced single-writer deploy
claims, lease renewal, and outcome recording.

Fencing: the fence token is returned once at claim time and stored as
its SHA-256; renew/complete/observe calls must present the plaintext
token, and a stale fence is FORBIDDEN (E-OPS-01). A completed run
replays its recorded outcome; a changed outcome conflicts.

Unknown outcomes and expired leases converge on
``pending_reconciliation`` — plan §7: lease expiry alone does not
prove the write failed, so no fenced path ever auto-marks a write
failed. Reconciliation is separate human work, not a blind retry."""
from __future__ import print_function

__author__ = "bibow"

import datetime
import hashlib
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..postgresql.deploy_run import DEPLOY_RUN_OUTCOMES, DeployRunModel
from ...types.release import DeployRunListType, DeployRunType
from ...utils.errors import (
    CONFLICT,
    FORBIDDEN,
    INVALID_TRANSITION,
    TENANT_SCOPE_INVALID,
    EngineError,
)
from .human_action_repo import HumanActionPGRepository
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository

DEPLOY_LEASE_SECONDS = 600
DEPLOY_RUN_ACTIVE_STATUSES = ("running", "pending_reconciliation")


def _token_hash(fence_token: str) -> str:
    return hashlib.sha256(str(fence_token).encode("utf-8")).hexdigest()


def fence_token_hash(fence_token: str) -> str:
    """Shared with the mutation so the plaintext token ships exactly once."""
    return _token_hash(fence_token)


def _lease_expired(row: Any, now: datetime.datetime) -> bool:
    """Naive datetimes (SQLite test storage) read as UTC."""
    lease_end = row.lease_expires_at
    if lease_end is not None and lease_end.tzinfo is None:
        lease_end = lease_end.replace(tzinfo=datetime.timezone.utc)
    return lease_end is not None and now > lease_end

class DeployRunPGRepository(PGEntityRepository):
    model_class = DeployRunModel
    key_attribute = "deploy_run_uuid"
    type_class = DeployRunType
    list_type_class = DeployRunListType
    list_field_name = "deploy_run_list"
    entity_name = "deploy_run"
    LIST_FILTERS = ("manifest_uuid", "status")

    def require(
        self, partition_key: str, deploy_run_uuid: str
    ) -> Any:
        row = self._get_row(partition_key, deploy_run_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"deploy run {deploy_run_uuid!r} does not exist in this "
                "tenant partition",
            )
        return row

    def _get_by_manifest(self, partition_key: str, manifest_uuid: str) -> Optional[Any]:
        return (
            self._session()
            .query(DeployRunModel)
            .filter(
                DeployRunModel.partition_key == partition_key,
                DeployRunModel.manifest_uuid == manifest_uuid,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def begin_run(
        self,
        session: Session,
        *,
        partition_key: str,
        manifest: Any,
        actor: dict,
    ) -> Tuple[Any, bool, Optional[str]]:
        """Create the fenced claim (status running, new lease); the
        same-manifest retry replays the existing claim.

        The fence token's plaintext leaves the system exactly once,
        here; only its SHA-256 is stored."""
        existing = self._get_by_manifest(partition_key, manifest.manifest_uuid)
        if existing is not None:
            return existing, False, None

        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        deploy_run_uuid = uuid4().hex
        fence_token = uuid4().hex + uuid4().hex
        row = DeployRunModel(
            partition_key=partition_key,
            deploy_run_uuid=deploy_run_uuid,
            manifest_uuid=manifest.manifest_uuid,
            site_uuid=manifest.site_uuid,
            target_uuid=manifest.target_uuid,
            manifest_hash=manifest.manifest_hash,
            status="running",
            fence_token_hash=_token_hash(fence_token),
            lease_seconds=DEPLOY_LEASE_SECONDS,
            lease_expires_at=now + datetime.timedelta(seconds=DEPLOY_LEASE_SECONDS),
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
            site_uuid=manifest.site_uuid,
            entity_type="deploy_run",
            entity_uuid=deploy_run_uuid,
            from_state=None,
            to_state="running",
            trigger="beginDeployRun",
            actor=actor,
            correlation_id=manifest.manifest_uuid,
        )
        HumanActionPGRepository().append_action(
            session,
            partition_key=partition_key,
            site_uuid=manifest.site_uuid,
            action_type="deploy_started",
            subject_type="release_manifest",
            subject_uuid=manifest.manifest_uuid,
            subject_hash=manifest.manifest_hash,
            actor=actor,
            details={"deploy_run_uuid": deploy_run_uuid},
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=manifest.site_uuid,
            operation="deploy_run.started",
            subject_type="deploy_run",
            subject_uuid=deploy_run_uuid,
            payload={
                "manifest_uuid": manifest.manifest_uuid,
                "manifest_hash": manifest.manifest_hash,
                "target_uuid": manifest.target_uuid,
            },
            actor=actor,
        )
        try:
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            if "uq_deploy_run_manifest" not in str(exc):
                raise
            # A concurrent claim won the unique fence; converge on the
            # single-claim contract like a plain retry.
            existing = self._get_by_manifest(partition_key, manifest.manifest_uuid)
            if existing is not None:
                return existing, False, None
            raise
        return row, True, fence_token

    def renew_lease(
        self,
        session: Session,
        *,
        partition_key: str,
        deploy_run_uuid: str,
        fence_token: str,
        actor: dict,
    ) -> Any:
        """Extend the active lease for the fence holder; a stale or
        wrong token is FORBIDDEN before any write is attempted."""
        row = self.require(partition_key, deploy_run_uuid)
        if row.fence_token_hash != _token_hash(fence_token):
            raise EngineError(
                FORBIDDEN,
                "the presented fence token does not match the current "
                "deploy claim; the caller is not the fenced worker",
                {"deploy_run_uuid": deploy_run_uuid},
            )
        if row.status not in DEPLOY_RUN_ACTIVE_STATUSES:
            raise EngineError(
                INVALID_TRANSITION,
                f"deploy run {deploy_run_uuid!r} is {row.status}; no "
                "lease is renewable on a terminal run",
                {"status": row.status},
            )
        row.lease_expires_at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(
            seconds=int(row.lease_seconds or DEPLOY_LEASE_SECONDS)
        )
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = datetime.datetime.now(datetime.timezone.utc)
        session.commit()
        return row

    def complete_run(
        self,
        session: Session,
        *,
        partition_key: str,
        deploy_run_uuid: str,
        fence_token: str,
        outcome: str,
        evidence: Optional[dict],
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Record the fenced outcome; an unknown outcome (or a valid
        worker claiming completion after its lease expired) parks the
        run in ``pending_reconciliation`` instead of declaring the
        write failed — reconciliation work, never a blind retry."""
        row = self.require(partition_key, deploy_run_uuid)
        if row.fence_token_hash != _token_hash(fence_token):
            raise EngineError(
                FORBIDDEN,
                "the presented fence token does not match the current "
                "deploy claim; the caller is not the fenced worker",
                {"deploy_run_uuid": deploy_run_uuid},
            )
        if row.status in ("completed", "failed"):
            if row.outcome == outcome:
                return row, False
            raise EngineError(
                CONFLICT,
                f"deploy run {deploy_run_uuid!r} already completed with "
                f"outcome {row.outcome}; {outcome!r} conflicts",
                {"recorded_outcome": row.outcome},
            )
        if row.status == "pending_reconciliation":
            raise EngineError(
                CONFLICT,
                "deploy run %r is pending reconciliation; completing it "
                "requires the reconciliation path, not another fenced "
                "attempt" % deploy_run_uuid,
            )
        now = datetime.datetime.now(datetime.timezone.utc)
        lease_expired = _lease_expired(row, now)
        from_state = row.status
        if outcome == "unknown" or lease_expired:
            # Not a failure: the write's fate is genuinely unresolved.
            row.status = "pending_reconciliation"
            row.outcome = None
            merged = dict(evidence or {})
            if outcome != "unknown":
                merged["claimed_outcome"] = outcome
            if lease_expired:
                merged["lease_expired"] = True
            if merged:
                row.evidence = merged
        else:
            row.status = outcome
            row.outcome = outcome
            row.completed_at = now
            if evidence is not None:
                row.evidence = evidence
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            entity_type="deploy_run",
            entity_uuid=deploy_run_uuid,
            from_state=from_state,
            to_state=row.status,
            trigger="completeDeployRun",
            actor=actor,
            correlation_id=row.manifest_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            operation=f"deploy_run.{row.status}",
            subject_type="deploy_run",
            subject_uuid=deploy_run_uuid,
            payload={
                "manifest_uuid": row.manifest_uuid,
                "manifest_hash": row.manifest_hash,
                "outcome": row.outcome,
            },
            actor=actor,
        )
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = now
        session.commit()
        return row, True

    # Fencing helpers for the observation append (E-06).
    def check_fence(self, row: Any, fence_token: str) -> None:
        if row.fence_token_hash != _token_hash(fence_token):
            raise EngineError(
                FORBIDDEN,
                "the presented fence token does not match the current "
                "deploy claim; the caller is not the fenced worker",
                {"deploy_run_uuid": row.deploy_run_uuid},
            )

    @staticmethod
    def outcomes() -> tuple:
        return DEPLOY_RUN_OUTCOMES


__all__ = [
    "DeployRunPGRepository",
    "DEPLOY_LEASE_SECONDS",
    "DEPLOY_RUN_ACTIVE_STATUSES",
    "fence_token_hash",
]
