# -*- coding: utf-8 -*-
"""putContentDraft (frozen contract): revision-checked draft
create/update for one document's locale draft (E-05).

Authoring surface: person (operator/editor) or the agent runtime
proposing content. Stale expected revisions are rejected with
STALE_SUBJECT. Every committed draft change records provenance as an
audit transition plus an outbox event in the same commit."""
from __future__ import print_function

from typing import Any

from graphene import Field, Int, JSONString, Mutation, String

from ..models.repositories import get_repo
from ..types.content import ContentDocumentType, LocaleContentType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from .common import error_payload


class PutContentDraft(Mutation):
    content_document = Field(ContentDocumentType)
    locale_content = Field(LocaleContentType)
    error = Field(EngineErrorType)

    class Arguments:
        document_uuid = String(required=False)
        site_uuid = String(required=False)
        collection_uuid = String(required=False)
        slug = String(required=False)
        title = String(required=False)
        document_type = String(required=False)
        locale = String(required=False)
        content = JSONString(required=True)
        expected_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "PutContentDraft":
        try:
            actor = authorize(info, "putContentDraft")
            partition = actor["partition_key"]
            from ..handlers.config import Config

            session = Config.db_session
            document_repo = get_repo("content_document")
            document, locale_content = document_repo.put_draft(
                session,
                partition_key=partition,
                site_uuid=kwargs.get("site_uuid"),
                collection_uuid=kwargs.get("collection_uuid"),
                document_uuid=kwargs.get("document_uuid"),
                slug=kwargs.get("slug"),
                title=kwargs.get("title"),
                document_type=kwargs.get("document_type"),
                locale=str(kwargs.get("locale") or "en"),
                content=dict(kwargs["content"] or {}),
                actor=actor,
                expected_revision=kwargs.get("expected_revision"),
            )
            session.commit()
            return PutContentDraft(
                content_document=document_repo.get_type(info, document),
                locale_content=get_repo("locale_content").get_type(
                    info, locale_content
                ),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return PutContentDraft(error=error_payload(exc))


__all__ = ["PutContentDraft"]
