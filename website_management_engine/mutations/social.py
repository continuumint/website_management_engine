# -*- coding: utf-8 -*-
"""E-09 social mutations (plan §4/§7/§9).

linkSocialAccount — person-only provisioning mapping (agent principals
FORBIDDEN); stores a credential *reference* only, secret-shaped values
refused like the E-07 mappings.

createSocialPostDraft / freezeSocialPostVersion — authoring. Freezing
copies the draft into an immutable version with a platform-bound post
hash (body + media + link metadata); an identical content hash dedupes
(replay), a stale draft revision is STALE_SUBJECT, and a later draft
edit freezes to a different hash, voiding prior authorization because
decisions bind the hash.

beginSocialPublication — one fenced claim per (version, destination).
Requires a recorded v0.3 human decision whose subject hash equals the
exact post hash AND whose destination equals the request's destination
(missing/wrong destination: FORBIDDEN); a wrong expectedPostHash is
STALE_SUBJECT; a destination whose platform mismatches the version
must name an account whose connection exists in-partition (else
CONFLICT). Real provider execution is out of scope.

recordSocialPublicationObservation / reconcileSocialPublication —
fenced verdict recording and reconciliation; unknown outcomes park the
publication (never an auto-failure, E-OPS-01); not-found cannot prove
absence, so it keeps the publication pending (plan §9)."""
from __future__ import print_function

import json
from typing import Any, Optional

from graphene import Boolean, Field, ID, Int, JSONString, List as GList, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..models.postgresql.base import normalize_row
from ..models.postgresql.social_account_connection import SOCIAL_PLATFORMS
from ..models.postgresql.social_publication import (
    PUBLICATION_RESULTS,
    RECONCILIATION_FINDINGS,
)
from ..types.social import (
    SocialAccountConnectionType,
    SocialPostDraftType,
    SocialPostVersionType,
    SocialPublicationType,
)
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import (
    CONFLICT,
    FORBIDDEN,
    STALE_SUBJECT,
    TENANT_SCOPE_INVALID,
    EngineError,
)
from ..utils.rls import set_rls_context
from .common import error_payload


def _parse_destination(destination: str):
    """A destination always names its platform, optionally followed by
    an account handle (``platform`` or ``platform:handle``)."""
    text = str(destination or "").strip()
    if not text:
        raise EngineError(
            CONFLICT,
            "destination is required on a social publication",
        )
    if ":" in text:
        platform, account_handle = text.split(":", 1)
    else:
        platform, account_handle = text, None
    platform = platform.strip().lower()
    if platform not in SOCIAL_PLATFORMS:
        raise EngineError(
            CONFLICT,
            f"destination platform must be one of {SOCIAL_PLATFORMS}; "
            f"got {platform!r}",
        )
    return platform, (account_handle or None)


class LinkSocialAccount(Mutation):
    social_account_connection = Field(SocialAccountConnectionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        platform = String(required=True)
        account_handle = String(required=True)
        credential_ref = String(required=True)
        mapping_notes = JSONString(required=False)
        duplicate_window_hours = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "LinkSocialAccount":
        try:
            actor = authorize(info, "linkSocialAccount")
            if actor["kind"] != "person":
                raise EngineError(
                    FORBIDDEN,
                    "linkSocialAccount is a person-only provisioning "
                    f"surface; principal {actor['principal']!r} "
                    f"({actor['kind']}) cannot bind social accounts",
                )
            platform = str(kwargs["platform"]).strip().lower()
            if platform not in SOCIAL_PLATFORMS:
                raise EngineError(
                    CONFLICT,
                    f"platform must be one of {SOCIAL_PLATFORMS}; got "
                    f"{platform!r}",
                )
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            site_repo = get_repo("site")
            site = site_repo.get(partition_key=partition, site_uuid=str(kwargs["site_uuid"]))
            if site is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "site %r does not exist in this tenant partition"
                    % kwargs["site_uuid"],
                )
            row, created = get_repo(
                "social_account_connection"
            ).link_account(
                session,
                partition_key=partition,
                site_uuid=str(kwargs["site_uuid"]),
                tenant_uuid=str(site["tenant_uuid"]),
                platform=platform,
                account_handle=str(kwargs["account_handle"]),
                credential_ref=str(kwargs["credential_ref"]),
                mapping_notes=kwargs.get("mapping_notes"),
                actor=actor,
            )
            return LinkSocialAccount(
                social_account_connection=get_repo(
                    "social_account_connection"
                ).get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return LinkSocialAccount(error=error_payload(exc))


class CreateSocialPostDraft(Mutation):
    social_post_draft = Field(SocialPostDraftType)
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        platform = String(required=True)
        body = String(required=True)
        media_refs = GList(String, required=True)
        link_metadata = JSONString(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateSocialPostDraft":
        try:
            actor = authorize(info, "createSocialPostDraft")
            platform = str(kwargs["platform"]).strip().lower()
            if platform not in SOCIAL_PLATFORMS:
                raise EngineError(
                    CONFLICT,
                    f"platform must be one of {SOCIAL_PLATFORMS}; got "
                    f"{platform!r}",
                )
            body = str(kwargs["body"])
            if not body.strip():
                raise EngineError(
                    CONFLICT,
                    "a social post draft requires a non-empty body",
                )
            media_refs = [str(ref) for ref in (kwargs["media_refs"] or [])]
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            site_uuid = str(kwargs["site_uuid"])
            site = get_repo("site").get(partition_key=partition, site_uuid=site_uuid)
            if site is None:
                from ..utils.errors import TENANT_SCOPE_INVALID

                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"site {site_uuid!r} does not exist in this tenant "
                    "partition",
                )
            row = get_repo("social_post_draft").create_draft(
                session,
                partition_key=partition,
                site_uuid=site_uuid,
                tenant_uuid=str(site["tenant_uuid"]),
                platform=platform,
                body=body,
                media_refs=media_refs,
                link_metadata=kwargs.get("link_metadata"),
                actor=actor,
            )
            return CreateSocialPostDraft(
                social_post_draft=get_repo("social_post_draft").get_type(info, row),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateSocialPostDraft(error=error_payload(exc))


class FreezeSocialPostVersion(Mutation):
    social_post_version = Field(SocialPostVersionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        draft_uuid = ID(required=True)
        expected_draft_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "FreezeSocialPostVersion":
        try:
            actor = authorize(info, "freezeSocialPostVersion")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            draft_repo = get_repo("social_post_draft")
            draft = draft_repo.require(partition, str(kwargs["draft_uuid"]))
            expected = kwargs.get("expected_draft_revision")
            if expected is not None and int(expected) != int(draft.revision or 0):
                raise EngineError(
                    STALE_SUBJECT,
                    "the draft changed since it was read (expected "
                    f"revision {expected}, found {draft.revision}); the "
                    "caller is acting on a stale subject",
                    {"draft_uuid": draft.draft_uuid},
                )
            if draft.platform not in SOCIAL_PLATFORMS:
                raise EngineError(
                    CONFLICT,
                    f"draft platform must be one of {SOCIAL_PLATFORMS}; "
                    f"got {draft.platform!r}",
                )
            row, created = get_repo("social_post_version").freeze_version(
                session, partition_key=partition, draft=draft, actor=actor
            )
            return FreezeSocialPostVersion(
                social_post_version=get_repo("social_post_version").get_type(
                    info, row
                ),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return FreezeSocialPostVersion(error=error_payload(exc))


class BeginSocialPublication(Mutation):
    social_publication = Field(SocialPublicationType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        version_uuid = ID(required=True)
        destination = String(required=True)
        expected_post_hash = String(required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "BeginSocialPublication":
        try:
            actor = authorize(info, "beginSocialPublication")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            version_repo = get_repo("social_post_version")
            version = version_repo.require(partition, str(kwargs["version_uuid"]))
            expected = str(kwargs["expected_post_hash"])
            if expected != version.post_hash:
                raise EngineError(
                    STALE_SUBJECT,
                    "expected_post_hash does not match the frozen post "
                    "content hash; the caller is acting on a stale "
                    "subject (a draft edit freezes to a different hash "
                    "and voids prior authorization)",
                    {"expected": expected},
                )
            destination = str(kwargs["destination"]).strip()
            dest_platform, account_handle = _parse_destination(destination)
            if dest_platform != version.platform:
                connection = None
                if account_handle:
                    connection = get_repo(
                        "social_account_connection"
                    ).find_by_platform_handle(partition, dest_platform, account_handle)
                if connection is None:
                    raise EngineError(
                        CONFLICT,
                        f"destination platform {dest_platform!r} does not "
                        f"match the version platform {version.platform!r} "
                        "and does not name an account connected in this "
                        "tenant partition",
                        {"destination": destination},
                    )
            publication_repo = get_repo("social_publication")
            decision = publication_repo.require_approved_decision(
                partition, version.version_uuid, version.post_hash, destination
            )
            if decision is None:
                raise EngineError(
                    FORBIDDEN,
                    "no recorded human decision approves the exact post "
                    "hash for this destination; request review through "
                    "requestContentReview (subject_type "
                    "social_post_version) and decide the pending request "
                    "through recordContentDecision binding the exact "
                    "destination",
                    {"version_uuid": version.version_uuid},
                )
            row, created, fence_token = publication_repo.begin_publication(
                session,
                partition_key=partition,
                version=version,
                destination=destination,
                actor=actor,
            )
            data = normalize_row(row)
            if fence_token is not None:
                data["fence_token"] = fence_token
            return BeginSocialPublication(
                social_publication=SocialPublicationType(**data),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return BeginSocialPublication(error=error_payload(exc))


class RecordSocialPublicationObservation(Mutation):
    social_publication = Field(SocialPublicationType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        publication_uuid = ID(required=True)
        fence_token = String(required=True)
        result = String(required=True)
        provider_refs = GList(String, required=True)
        observation = JSONString(required=True)
        signature = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RecordSocialPublicationObservation":
        try:
            actor = authorize(info, "recordSocialPublicationObservation")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            result = str(kwargs["result"]).strip()
            if result not in PUBLICATION_RESULTS:
                raise EngineError(
                    CONFLICT,
                    f"result must be one of {PUBLICATION_RESULTS}; got "
                    f"{result!r}",
                )
            provider_refs = [str(ref) for ref in (kwargs["provider_refs"] or [])]
            observation = kwargs["observation"]
            publication_repo = get_repo("social_publication")
            row, obs_row, created = publication_repo.record_observation(
                session,
                partition_key=partition,
                publication_uuid=str(kwargs["publication_uuid"]),
                fence_token=str(kwargs["fence_token"]),
                result=result,
                provider_refs=provider_refs,
                observation=observation,
                signature=kwargs.get("signature"),
                actor=actor,
            )
            return RecordSocialPublicationObservation(
                social_publication=publication_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RecordSocialPublicationObservation(error=error_payload(exc))


class ReconcileSocialPublication(Mutation):
    social_publication = Field(SocialPublicationType)
    error = Field(EngineErrorType)

    class Arguments:
        publication_uuid = ID(required=True)
        fence_token = String(required=True)
        finding = String(required=True)
        provider_refs = GList(String, required=True)
        evidence = JSONString(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "ReconcileSocialPublication":
        try:
            actor = authorize(info, "reconcileSocialPublication")
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            finding = str(kwargs["finding"]).strip()
            if finding not in RECONCILIATION_FINDINGS:
                raise EngineError(
                    CONFLICT,
                    f"finding must be one of {RECONCILIATION_FINDINGS}; "
                    f"got {finding!r}",
                )
            provider_refs = [str(ref) for ref in (kwargs["provider_refs"] or [])]
            publication_repo = get_repo("social_publication")
            row = publication_repo.reconcile(
                session,
                partition_key=partition,
                publication_uuid=str(kwargs["publication_uuid"]),
                fence_token=str(kwargs["fence_token"]),
                finding=finding,
                provider_refs=provider_refs,
                evidence=kwargs.get("evidence"),
                actor=actor,
            )
            return ReconcileSocialPublication(
                social_publication=publication_repo.get_type(info, row),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return ReconcileSocialPublication(error=error_payload(exc))


__all__ = [
    "LinkSocialAccount",
    "CreateSocialPostDraft",
    "FreezeSocialPostVersion",
    "BeginSocialPublication",
    "RecordSocialPublicationObservation",
    "ReconcileSocialPublication",
]
