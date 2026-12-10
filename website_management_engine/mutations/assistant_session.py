# -*- coding: utf-8 -*-
"""Session mutations (frozen contract): createAssistantSession /
expireAssistantSession (S2-2).

Sessions bind a gateway-bound visitor token to one site and the site's
active configuration version; only the token hash is stored. Expiry is
idempotent and a service/principal-safe maintenance write."""
from __future__ import print_function

__author__ = "bibow"

import hashlib
from typing import Any

import pendulum
from graphene import Boolean, Field, Int, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.assistant_session import AssistantSessionType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import CONFLICT, EngineError
from .common import error_payload

DEFAULT_SESSION_TTL_SECONDS = 3600


def _token_hash(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


class CreateAssistantSession(Mutation):
    assistant_session = Field(AssistantSessionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        # Opaque visitor token from the bound public relay; only its
        # hash is persisted.
        token = String(required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateAssistantSession":
        try:
            actor = authorize(info, "createAssistantSession")
            partition = actor["partition_key"]
            site_repo = get_repo("site")
            site_row = site_repo.get_row_by_origin_or_uuid(
                partition, str(kwargs["site_uuid"]).strip()
            )
            if site_row is None:
                raise EngineError(
                    CONFLICT,
                    "site does not exist in this tenant partition",
                )
            if not site_row.active_config_version_uuid:
                raise EngineError(
                    CONFLICT,
                    "no active assistant configuration for this site; "
                    "activate one first (plan §5)",
                )

            session = Config.db_session
            session_repo = get_repo("assistant_session")
            row, created = session_repo.create_session(
                session,
                partition_key=partition,
                site_uuid=site_row.site_uuid,
                config_version_uuid=str(
                    site_row.active_config_version_uuid
                ),
                token_hash=_token_hash(str(kwargs["token"])),
                owner_principal=str(
                    actor.get("on_behalf_of") or actor["principal"]
                ),
                expires_at=_expiry_for(partition, site_row),
                actor=actor,
            )
            session.commit()
            return CreateAssistantSession(
                assistant_session=session_repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateAssistantSession(error=error_payload(exc))


class ExpireAssistantSession(Mutation):
    assistant_session = Field(AssistantSessionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        session_uuid = String(required=True)
        expected_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "ExpireAssistantSession":
        try:
            actor = authorize(info, "expireAssistantSession")
            session = Config.db_session
            session_repo = get_repo("assistant_session")
            row, changed = session_repo.expire_session(
                session,
                partition_key=actor["partition_key"],
                session_uuid=str(kwargs["session_uuid"]).strip(),
                actor=actor,
                expected_revision=kwargs.get("expected_revision"),
            )
            session.commit()
            return ExpireAssistantSession(
                assistant_session=session_repo.get_type(info, row),
                replayed=not changed,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return ExpireAssistantSession(error=error_payload(exc))


def _expiry_for(partition_key: str, site_row: Any) -> Any:
    from ..models.repositories.assistant_config_version_repo import (
        AssistantConfigVersionPGRepository,
    )

    version_row = (
        get_repo("assistant_config_version")._get_row(
            partition_key, site_row.active_config_version_uuid
        )
        or None
    )
    policy = dict(getattr(version_row, "session_expiry_policy", None) or {})
    seconds = int(
        policy.get("session_ttl_seconds") or DEFAULT_SESSION_TTL_SECONDS
    )
    return pendulum.now("UTC").add(seconds=seconds)


__all__ = ["CreateAssistantSession", "ExpireAssistantSession"]
