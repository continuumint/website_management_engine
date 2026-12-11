# -*- coding: utf-8 -*-
"""E-06 release integrity mutations (plan §4/§7):

freezeReleaseManifest — validates item hash completeness (every item
binds subject_uuid, subject_hash and exact_version), freezes
immutable, dedupes on the manifest content hash; an identical call
replays, an edited item set freezes to a different hash, which the
v0.3 decision flow (recordContentDecision binds the exact subject
hash) does not authorize — edits invalidate affected authorization
implicitly.

beginDeployRun — fences one deploy claim on the exact manifest hash:
wrong hash STALE_SUBJECT, missing recorded human approve decision
FORBIDDEN (no new approval path: the manifest's pending decision
request is decided through recordContentDecision), otherwise a lease +
fence-token claim that replays on retry.

renewDeployLease / completeDeployRun — fence-token guarded; an unknown
outcome or an expired lease parks the run in pending_reconciliation
(plan §7: lease expiry alone does not prove the write failed).

appendProviderDeployment — HMAC-verified, replay-protected,
append-only provider observation; no unsigned callback is accepted."""
from __future__ import print_function

import json
from typing import Any, Dict, List

from graphene import Boolean, Field, ID, JSONString, List as GList, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..models.postgresql.base import normalize_row
from ..types.release import (
    DeployRunListType,
    DeployRunType,
    ReleaseManifestListType,
    ReleaseManifestType,
    ReleaseItemListType,
    ProviderDeploymentType,
)
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import (
    CONFLICT,
    FORBIDDEN,
    STALE_SUBJECT,
    EngineError,
)
from ..utils.rls import set_rls_context
from .common import error_payload

DEPLOY_OUTCOMES = ("completed", "failed", "unknown")


def _parse_items(raw_items: List[str]) -> List[dict]:
    """Boundary validation for the frozen item set (E-REL-01).

    Every item must carry its exact version binding: subject_uuid, a
    64-hex subject_hash, and exact_version. Anything else is refused
    before any row is written."""
    items: List[dict] = []
    for raw in raw_items or []:
        try:
            item = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise EngineError(
                CONFLICT,
                f"release item is not valid JSON: {exc}",
            ) from exc
        if not isinstance(item, dict):
            raise EngineError(
                CONFLICT,
                "each release item must be a JSON object",
            )
        if item.get("item_type") != "content_version":
            raise EngineError(
                CONFLICT,
                "release item item_type must be 'content_version'; "
                f"got {item.get('item_type')!r}",
            )
        for key in ("subject_uuid", "subject_hash", "exact_version"):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip():
                raise EngineError(
                    CONFLICT,
                    f"release item is missing its exact-version binding "
                    f"{key!r}; freeze requires every item to bind the "
                    "exact content hash and version",
                    {"item": item.get("subject_uuid")},
                )
        if (
            len(item["subject_hash"]) != 64
            or any(c not in "0123456789abcdefABCDEF" for c in item["subject_hash"])
        ):
            raise EngineError(
                CONFLICT,
                "release item subject_hash must be a 64-character hex "
                "content hash",
                {"subject_uuid": item["subject_uuid"]},
            )
        items.append(item)
    if not items:
        raise EngineError(
            CONFLICT,
            "a release manifest requires at least one item",
        )
    return items


class FreezeReleaseManifest(Mutation):
    release_manifest = Field(ReleaseManifestType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        title = String(required=True)
        target_uuid = String(required=True)
        items = GList(String, required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "FreezeReleaseManifest":
        try:
            actor = authorize(info, "freezeReleaseManifest")
            partition = actor["partition_key"]
            items = _parse_items(list(kwargs["items"]))
            site_uuid = str(kwargs["site_uuid"])
            target_uuid = str(kwargs["target_uuid"])
            session = Config.db_session
            set_rls_context(session, partition)
            target_repo = get_repo("deployment_target")
            target = target_repo.require_authorized(partition, target_uuid)
            if target.site_uuid != site_uuid:
                raise EngineError(
                    FORBIDDEN,
                    f"deployment target {target_uuid!r} is not authorized "
                    f"for site {site_uuid!r}; the manifest binds only its "
                    "authorized account/target mapping",
                    {"target_uuid": target_uuid},
                )
            manifest_repo = get_repo("release_manifest")
            row, created = manifest_repo.freeze_manifest(
                session,
                partition_key=partition,
                site_uuid=site_uuid,
                target_uuid=target_uuid,
                title=str(kwargs["title"]),
                items=items,
                actor=actor,
            )
            return FreezeReleaseManifest(
                release_manifest=manifest_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return FreezeReleaseManifest(error=error_payload(exc))


class BeginDeployRun(Mutation):
    deploy_run = Field(DeployRunType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        manifest_uuid = ID(required=True)
        expected_manifest_hash = String(required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "BeginDeployRun":
        try:
            actor = authorize(info, "beginDeployRun")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            manifest_repo = get_repo("release_manifest")
            manifest = manifest_repo.require(
                partition, str(kwargs["manifest_uuid"])
            )
            expected = str(kwargs["expected_manifest_hash"])
            if expected != manifest.manifest_hash:
                raise EngineError(
                    STALE_SUBJECT,
                    "expected_manifest_hash does not match the frozen "
                    "manifest content hash; the caller is acting on a "
                    "stale subject",
                    {"expected": expected},
                )
            decision = manifest_repo.require_approved_decision(
                partition, manifest.manifest_hash
            )
            if decision is None:
                raise EngineError(
                    FORBIDDEN,
                    "no recorded human decision approves the exact manifest "
                    "hash; decide the manifest's pending release request "
                    "through recordContentDecision before deploying",
                    {"manifest_uuid": manifest.manifest_uuid},
                )
            get_repo("deployment_target").require_authorized(
                partition, manifest.target_uuid
            )
            deploy_repo = get_repo("deploy_run")
            row, created, fence_token = deploy_repo.begin_run(
                session, partition_key=partition, manifest=manifest, actor=actor
            )
            data = normalize_row(row)
            data["fence_token"] = fence_token
            return BeginDeployRun(
                deploy_run=DeployRunType(**data),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return BeginDeployRun(error=error_payload(exc))


class RenewDeployLease(Mutation):
    deploy_run = Field(DeployRunType)
    error = Field(EngineErrorType)

    class Arguments:
        deploy_run_uuid = ID(required=True)
        fence_token = String(required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RenewDeployLease":
        try:
            actor = authorize(info, "renewDeployLease")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            deploy_repo = get_repo("deploy_run")
            row = deploy_repo.renew_lease(
                session,
                partition_key=partition,
                deploy_run_uuid=str(kwargs["deploy_run_uuid"]),
                fence_token=str(kwargs["fence_token"]),
                actor=actor,
            )
            return RenewDeployLease(
                deploy_run=deploy_repo.get_type(info, row),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RenewDeployLease(error=error_payload(exc))


class CompleteDeployRun(Mutation):
    deploy_run = Field(DeployRunType)
    error = Field(EngineErrorType)

    class Arguments:
        deploy_run_uuid = ID(required=True)
        fence_token = String(required=True)
        outcome = String(required=True)
        evidence = JSONString(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CompleteDeployRun":
        try:
            actor = authorize(info, "completeDeployRun")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            outcome = str(kwargs["outcome"]).strip()
            if outcome not in DEPLOY_OUTCOMES:
                raise EngineError(
                    CONFLICT,
                    f"outcome must be one of {DEPLOY_OUTCOMES}; got "
                    f"{outcome!r}",
                )
            deploy_repo = get_repo("deploy_run")
            row, created = deploy_repo.complete_run(
                session,
                partition_key=partition,
                deploy_run_uuid=str(kwargs["deploy_run_uuid"]),
                fence_token=str(kwargs["fence_token"]),
                outcome=outcome,
                evidence=kwargs.get("evidence"),
                actor=actor,
            )
            return CompleteDeployRun(
                deploy_run=deploy_repo.get_type(info, row),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CompleteDeployRun(error=error_payload(exc))


class AppendProviderDeployment(Mutation):
    provider_deployment = Field(ProviderDeploymentType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        deploy_run_uuid = ID(required=True)
        fence_token = String(required=True)
        observation = JSONString(required=True)
        signature = String(required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "AppendProviderDeployment":
        try:
            actor = authorize(info, "appendProviderDeployment")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            provider_repo = get_repo("provider_deployment")
            row, created = provider_repo.append_observation(
                session,
                partition_key=partition,
                deploy_run_uuid=str(kwargs["deploy_run_uuid"]),
                fence_token=str(kwargs["fence_token"]),
                observation=kwargs["observation"],
                signature=str(kwargs["signature"]),
                actor=actor,
            )
            return AppendProviderDeployment(
                provider_deployment=provider_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return AppendProviderDeployment(error=error_payload(exc))


__all__ = [
    "FreezeReleaseManifest",
    "BeginDeployRun",
    "RenewDeployLease",
    "CompleteDeployRun",
    "AppendProviderDeployment",
    "DEPLOY_OUTCOMES",
]
