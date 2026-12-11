# -*- coding: utf-8 -*-
"""createContentVersion (frozen contract): one immutable content
snapshot with source hash (E-05).

The version row is the only writer path and it is insert-only: the
same content hash replays on the existing snapshot instead of
duplicating it, and no mutation path exists that changes an existing
version. Provenance (source type, reference and source hash) is
recorded on the row."""
from __future__ import print_function

from typing import Any

from graphene import Boolean, Field, JSONString, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.content import ContentVersionType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import TENANT_SCOPE_INVALID, EngineError
from .common import error_payload


class CreateContentVersion(Mutation):
    content_version = Field(ContentVersionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        document_uuid = String(required=True)
        locale = String(required=False)
        content = JSONString(required=False)
        source_type = String(required=False)
        source_ref = String(required=False)
        source_hash = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateContentVersion":
        try:
            actor = authorize(info, "createContentVersion")
            partition = actor["partition_key"]
            repository = get_repo("locale_content")
            locale_row = repository.get_by_document_locale(
                partition, kwargs["document_uuid"],
                str(kwargs.get("locale") or "en"),
            )
            if locale_row is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"no draft exists for document "
                    f"{kwargs['document_uuid']!r} in this tenant partition; "
                    "snapshot creation snapshots an existing draft",
                )
            content = dict(kwargs["content"]) if kwargs.get("content") else dict(
                locale_row.content or {}
            )
            session = Config.db_session
            from ..utils.rls import set_rls_context

            set_rls_context(session, partition)
            version_row, created = get_repo("content_version").create_version(
                session,
                partition_key=partition,
                locale_content=locale_row,
                content=content,
                source_type=str(kwargs.get("source_type") or "manual"),
                source_ref=kwargs.get("source_ref"),
                source_hash=kwargs.get("source_hash"),
                actor=actor,
            )
            session.commit()
            return CreateContentVersion(
                content_version=get_repo("content_version").get_type(
                    info, version_row
                ),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateContentVersion(error=error_payload(exc))


__all__ = ["CreateContentVersion"]
