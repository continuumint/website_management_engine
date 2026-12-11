# -*- coding: utf-8 -*-
"""ContentDocument repository (E-05): document reads and the
revision-checked draft orchestration behind putContentDraft."""
from __future__ import print_function

import datetime
from typing import Optional
from uuid import uuid4

from ..postgresql.base import normalize_row
from ..postgresql.content_document import ContentDocumentModel
from ...types.content import ContentDocumentListType, ContentDocumentType
from ...utils.errors import STALE_SUBJECT, TENANT_SCOPE_INVALID, EngineError
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository


class ContentDocumentPGRepository(PGEntityRepository):
    model_class = ContentDocumentModel
    key_attribute = "document_uuid"
    type_class = ContentDocumentType
    list_type_class = ContentDocumentListType
    list_field_name = "content_document_list"
    entity_name = "content_document"
    LIST_FILTERS = ("site_uuid", "collection_uuid", "document_type", "slug")

    def get_by_collection_slug(
        self, partition_key: str, collection_uuid: str, slug: str
    ):
        return (
            self._session()
            .query(ContentDocumentModel)
            .filter(
                ContentDocumentModel.partition_key == partition_key,
                ContentDocumentModel.collection_uuid == collection_uuid,
                ContentDocumentModel.slug == slug,
            )
            .first()
        )

    def require(self, partition_key: str, document_uuid: str):
        row = self._get_row(partition_key, document_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"content document {document_uuid!r} does not exist in "
                "this tenant partition",
            )
        return row

    def insert_shadow_document(
        self,
        session,
        *,
        partition_key,
        site_uuid,
        collection_uuid,
        slug,
        title,
        locale,
        content,
        actor,
    ):
        """Create one document plus its locale draft during a shadow
        import; provenance (transition + outbox) is appended inside
        the caller's transaction."""
        now = datetime.datetime.now(datetime.timezone.utc)
        document = ContentDocumentModel(
            partition_key=partition_key,
            document_uuid=uuid4().hex,
            site_uuid=site_uuid,
            collection_uuid=collection_uuid,
            slug=slug,
            title=title,
            document_type="page",
            source="shadow_import",
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(document)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            entity_type="content_document",
            entity_uuid=document.document_uuid,
            from_state=None,
            to_state="draft",
            trigger="importShadowContent",
            actor=actor,
            correlation_id=document.document_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            operation="content_draft.created",
            subject_type="content_document",
            subject_uuid=document.document_uuid,
            payload={
                "document_uuid": document.document_uuid,
                "collection_uuid": collection_uuid,
                "slug": slug,
                "locale": locale,
                "source": actor.get("source", "manual"),
                "actor": actor["principal"],
            },
            actor=actor,
        )
        return document

    def put_draft(
        self,
        session,
        *,
        partition_key: str,
        site_uuid: Optional[str],
        collection_uuid: Optional[str],
        document_uuid: Optional[str],
        slug: Optional[str],
        title: Optional[str],
        document_type: Optional[str],
        locale: str,
        content: dict,
        actor: dict,
        expected_revision: Optional[int] = None,
    ):
        """Create or revise one document's draft (frozen contract
        putContentDraft). Existing drafts move under a CAS revision;
        every committed change records provenance as an audit
        transition plus an outbox event in the same commit."""
        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]

        if document_uuid:
            document = self.require(partition_key, document_uuid)
            if expected_revision is not None and int(expected_revision) != int(
                document.revision or 0
            ):
                raise EngineError(
                    STALE_SUBJECT,
                    f"content document {document_uuid!r} changed since it "
                    f"was read (expected revision {expected_revision}, "
                    f"found {document.revision})",
                    {"document_uuid": document_uuid},
                )
        else:
            if not site_uuid or not collection_uuid or not slug or not title:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "creating a draft requires site_uuid, collection_uuid, "
                    "slug and title",
                )
            existing = self.get_by_collection_slug(
                partition_key, collection_uuid, slug
            )
            if existing is not None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"a document with slug {slug!r} already exists in this "
                    "collection; pass document_uuid to revise its draft",
                )
            document = ContentDocumentModel(
                partition_key=partition_key,
                document_uuid=uuid4().hex,
                site_uuid=site_uuid,
                collection_uuid=collection_uuid,
                slug=slug,
                title=title,
                document_type=document_type or "page",
                source=actor.get("source", "manual"),
                revision=0,
                created_by=principal,
                created_at=now,
                updated_by=principal,
                updated_at=now,
            )
            session.add(document)
            site_uuid = site_uuid
            StateTransitionPGRepository().append_transition(
                session,
                partition_key=partition_key,
                site_uuid=site_uuid,
                entity_type="content_document",
                entity_uuid=document.document_uuid,
                from_state=None,
                to_state="draft",
                trigger="putContentDraft",
                actor=actor,
                correlation_id=document.document_uuid,
            )
            OutboxEventPGRepository().append_outbox(
                session,
                partition_key=partition_key,
                site_uuid=site_uuid,
                operation="content_draft.created",
                subject_type="content_document",
                subject_uuid=document.document_uuid,
                payload={
                    "document_uuid": document.document_uuid,
                    "collection_uuid": collection_uuid,
                    "slug": slug,
                    "locale": locale,
                    "source": actor.get("source", "manual"),
                    "actor": principal,
                },
                actor=actor,
            )
            document_uuid = document.document_uuid

        document.revision = int(document.revision or 0) + 1
        document.updated_by = principal
        document.updated_at = now
        if title:
            document.title = title
        if document_type:
            document.document_type = document_type

        from .locale_content_repo import LocaleContentPGRepository

        locale_repo = LocaleContentPGRepository()
        locale_row = locale_repo.get_by_document_locale(
            partition_key, document_uuid, locale
        )
        if locale_row is None:
            locale_row = locale_repo.insert_draft(
                session,
                partition_key=partition_key,
                site_uuid=document.site_uuid,
                document_uuid=document_uuid,
                locale=locale,
                content=content,
                source=actor.get("source", "manual"),
                actor=actor,
            )
        else:
            locale_row, _ = locale_repo.update_draft(
                session,
                partition_key=partition_key,
                locale_content_uuid=locale_row.locale_content_uuid,
                content=content,
                actor=actor,
            )
        return document, locale_row


__all__ = ["ContentDocumentPGRepository"]
