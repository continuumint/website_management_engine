# -*- coding: utf-8 -*-
"""ProviderDeployment repository (E-06, plan §7): append-only, signed
provider observations for a fenced deploy run.

The HMAC over the canonical observation must verify against the
tenant's secret reference (invalid signature FORBIDDEN, no unsigned
callback is ever recorded); the observation hash replays (same content
returns the original row); the raw webhook receipt is appended in the
same commit."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.provider_deployment import ProviderDeploymentModel
from ...types.release import ProviderDeploymentListType, ProviderDeploymentType
from ...utils.crypto import content_hash, hmac_payload, resolve_hmac_key
from ...utils.errors import FORBIDDEN, INVALID_TRANSITION, TENANT_SCOPE_INVALID, EngineError
from .deploy_run_repo import DeployRunPGRepository
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .tenant_repo import TenantPGRepository
from .webhook_receipt_repo import WebhookReceiptPGRepository


class ProviderDeploymentPGRepository(PGEntityRepository):
    model_class = ProviderDeploymentModel
    key_attribute = "provider_uuid"
    type_class = ProviderDeploymentType
    list_type_class = ProviderDeploymentListType
    list_field_name = "provider_deployment_list"
    entity_name = "provider_deployment"
    LIST_FILTERS = ("deploy_run_uuid",)

    def append_observation(
        self,
        session: Session,
        *,
        partition_key: str,
        deploy_run_uuid: str,
        fence_token: str,
        observation: dict,
        signature: str,
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Verify fence + HMAC + tenant match, then append the
        immutable observation (replaying a repeated observation hash)
        with the raw receipt in one commit."""
        run = DeployRunPGRepository().require(partition_key, deploy_run_uuid)
        DeployRunPGRepository().check_fence(run, fence_token)
        if run.status == "completed" or run.status == "failed":
            raise EngineError(
                INVALID_TRANSITION,
                f"deploy run {deploy_run_uuid!r} is {run.status}; no "
                "further observations attach to a terminal run",
                {"status": run.status},
            )
        tenant_row = TenantPGRepository().get_row_by_partition(partition_key)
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
        if expected != str(signature or "").strip().lower():
            raise EngineError(
                FORBIDDEN,
                "provider observation signature does not verify against "
                "the tenant HMAC secret reference; the callback is "
                "refused, never stored",
            )
        observation_hash = content_hash(observation)
        existing = (
            self._session()
            .query(ProviderDeploymentModel)
            .filter(
                ProviderDeploymentModel.partition_key == partition_key,
                ProviderDeploymentModel.observation_hash == observation_hash,
            )
            .first()
        )
        if existing is not None:
            return existing, False

        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        provider_uuid = uuid4().hex
        row = ProviderDeploymentModel(
            partition_key=partition_key,
            provider_uuid=provider_uuid,
            deploy_run_uuid=deploy_run_uuid,
            observation_hash=observation_hash,
            observation=observation,
            signature=str(signature),
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        WebhookReceiptPGRepository().append_receipt(
            session,
            partition_key=partition_key,
            deploy_run_uuid=deploy_run_uuid,
            source="provider_callback",
            payload=observation,
            signature=str(signature),
            verified=True,
            actor=actor,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=run.site_uuid,
            operation="provider_deployment.observed",
            subject_type="provider_deployment",
            subject_uuid=provider_uuid,
            payload={
                "deploy_run_uuid": deploy_run_uuid,
                "observation_hash": observation_hash,
            },
            actor=actor,
        )
        session.commit()
        return row, True


__all__ = ["ProviderDeploymentPGRepository"]
