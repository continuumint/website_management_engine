# -*- coding: utf-8 -*-
"""LocaleContent repository (E-05): the per-locale mutable draft."""
from __future__ import print_function

import datetime
from typing import Any, Optional
from uuid import uuid4

from ..postgresql.locale_content import LocaleContentModel
from ...types.content import LocaleContentListType, LocaleContentType
from ...utils.errors import STALE_SUBJECT, TENANT_SCOPE_INVALID, EngineError
from .outbox_event_repo import OutboxEventPGRepository
from .state_transition_repo import StateTransitionPGRepository
from .pg_base import PGEntityRepository


class LocaleContentPGRepository(PGEntityRepository):
    model_class = LocaleContentModel
    key_attribute = "locale_content_uuid"
    type_class = LocaleContentType
    list_type_class = LocaleContentListType
    list_field_name = "locale_content_list"
    entity_name = "locale_content"
    LIST_FILTERS = ("site_uuid", "document_uuid", "locale", "status")

    def get_by_document_locale(
        self,
        partition_key: str,
        document_uuid: str,
        locale: str,
        session: Optional[Any] = None,
    ):
        query = (session or self._session()).query(LocaleContentModel)
        return (
            query.filter(
                LocaleContentModel.partition_key == partition_key,
                LocaleContentModel.document_uuid == document_uuid,
                LocaleContentModel.locale == locale,
            )
            .first()
        )

    def insert_draft(
        self,
        session,
        *,
        partition_key: str,
        site_uuid: str,
        document_uuid: str,
        locale: str,
        content: dict,
        source: str,
        actor: dict,
    ):
        now = datetime.datetime.now(datetime.timezone.utc)
        row = LocaleContentModel(
            partition_key=partition_key,
            locale_content_uuid=uuid4().hex,
            site_uuid=site_uuid,
            document_uuid=document_uuid,
            locale=locale,
            status="draft",
            content=content,
            source=source,
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row

    def update_draft(
        self,
        session,
        *,
        partition_key: str,
        locale_content_uuid: str,
        content: dict,
        actor: dict,
        expected_revision: Optional[int] = None,
    ):
        """One guarded draft edit; provenance (transition + outbox) is
        appended inside the caller's transaction."""
        row = self._get_row(partition_key, locale_content_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"locale content {locale_content_uuid!r} does not exist "
                "in this tenant partition",
            )
        if expected_revision is not None and int(expected_revision) != int(
            row.revision or 0
        ):
            raise EngineError(
                STALE_SUBJECT,
                f"locale content {locale_content_uuid!r} changed since it "
                f"was read (expected revision {expected_revision}, found "
                f"{row.revision})",
                {"locale_content_uuid": locale_content_uuid},
            )
        now = datetime.datetime.now(datetime.timezone.utc)
        row.content = content
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = now
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            entity_type="locale_content",
            entity_uuid=row.locale_content_uuid,
            from_state="draft",
            to_state="draft",
            trigger="putContentDraft",
            actor=actor,
            correlation_id=row.document_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            operation="content_draft.updated",
            subject_type="locale_content",
            subject_uuid=row.locale_content_uuid,
            payload={
                "document_uuid": row.document_uuid,
                "locale": row.locale,
                "source": actor.get("source", "manual"),
                "actor": actor["principal"],
            },
            actor=actor,
        )
        return row, True


__all__ = ["LocaleContentPGRepository"]
