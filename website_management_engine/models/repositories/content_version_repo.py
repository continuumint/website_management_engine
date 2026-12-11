# -*- coding: utf-8 -*-
"""ContentVersion repository (E-05): immutable snapshots.

``insert_update`` is deliberately rejected — version rows have no
mutation path. ``create_version`` inserts one commit-atomic row with
provenance; a same-content-hash snapshot creation replays on the
existing row instead of duplicating it."""
from __future__ import print_function

import datetime
from typing import Any, Optional
from uuid import uuid4

from ..postgresql.content_version import ContentVersionModel
from ...types.content import ContentVersionListType, ContentVersionType
from ...utils.crypto import content_hash
from ...utils.errors import STALE_SUBJECT, TENANT_SCOPE_INVALID, EngineError
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository


class ContentVersionPGRepository(PGEntityRepository):
    model_class = ContentVersionModel
    key_attribute = "version_uuid"
    type_class = ContentVersionType
    list_type_class = ContentVersionListType
    list_field_name = "content_version_list"
    entity_name = "content_version"
    LIST_FILTERS = (
        "site_uuid",
        "document_uuid",
        "locale_content_uuid",
        "content_hash",
    )
    order_column = "version_no"

    def insert_update(self, info: Any, **kwargs: Any) -> None:
        raise ValueError(
            "ContentVersion rows are immutable snapshots; there is no "
            "mutation path that changes an existing version. Create a "
            "new version with createContentVersion / importShadowContent."
        )

    def delete(self, info: Any, **kwargs: Any) -> bool:
        return False

    def require(self, partition_key: str, version_uuid: str):
        row = self._get_row(partition_key, version_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"content version {version_uuid!r} does not exist in this "
                "tenant partition",
            )
        return row

    def find_by_content_hash(
        self,
        partition_key: str,
        locale_content_uuid: str,
        content_hash: str,
        session: Optional[Any] = None,
    ):
        query = (session or self._session()).query(ContentVersionModel)
        return (
            query.filter(
                ContentVersionModel.partition_key == partition_key,
                ContentVersionModel.locale_content_uuid == locale_content_uuid,
                ContentVersionModel.content_hash == content_hash,
            )
            .first()
        )

    def next_version_no(
        self, partition_key: str, locale_content_uuid: str
    ) -> int:
        latest = (
            self._session()
            .query(ContentVersionModel)
            .filter(
                ContentVersionModel.partition_key == partition_key,
                ContentVersionModel.locale_content_uuid == locale_content_uuid,
            )
            .order_by(ContentVersionModel.version_no.desc())
            .first()
        )
        return int(latest.version_no or 0) + 1 if latest else 1

    def list_for_document(
        self, info: Any, **filters: Any
    ) -> ContentVersionListType:
        partition_key = info.context.get("partition_key")
        query = self._session().query(ContentVersionModel).filter(
            ContentVersionModel.partition_key == partition_key
        )
        for column in self.LIST_FILTERS:
            value = filters.get(column)
            if value is not None:
                query = query.filter(getattr(self.model_class, column) == value)
        page_number = max(int(filters.get("page_number") or 1), 1)
        limit = int(filters.get("limit") or 50)
        total = query.count()
        rows = (
            query.order_by(ContentVersionModel.version_no.desc())
            .offset((page_number - 1) * limit)
            .limit(limit)
            .all()
        )
        items = [self.get_type(info, row) for row in rows]
        return self.list_type_class(
            **{
                self.list_field_name: items,
                "total": total,
                "page_number": page_number,
                "page_size": limit,
            }
        )

    def create_version(
        self,
        session,
        *,
        partition_key: str,
        locale_content,
        content: dict,
        source_type: str,
        source_ref: Optional[str],
        source_hash: Optional[str],
        actor: dict,
    ):
        """Insert one immutable version row inside the caller's
        transaction. Idempotent on content hash: the existing snapshot
        is returned (created=False) instead of a duplicate row."""
        document_uuid = locale_content.document_uuid
        content_hash_value = content_hash(content)
        existing = self.find_by_content_hash(
            partition_key, locale_content.locale_content_uuid,
            content_hash_value, session=session,
        )
        if existing is not None:
            return existing, False


        now = datetime.datetime.now(datetime.timezone.utc)
        row = ContentVersionModel(
            partition_key=partition_key,
            version_uuid=uuid4().hex,
            site_uuid=locale_content.site_uuid,
            document_uuid=document_uuid,
            locale_content_uuid=locale_content.locale_content_uuid,
            locale=locale_content.locale,
            version_no=self.next_version_no(
                partition_key, locale_content.locale_content_uuid
            ),
            content_hash=content_hash_value,
            content=content,
            source_type=source_type,
            source_ref=source_ref,
            source_hash=source_hash,
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=locale_content.site_uuid,
            entity_type="content_version",
            entity_uuid=row.version_uuid,
            from_state="draft",
            to_state="snapshot",
            trigger=source_type,
            actor=actor,
            correlation_id=document_uuid,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=locale_content.site_uuid,
            operation="content_version.created",
            subject_type="content_version",
            subject_uuid=row.version_uuid,
            payload={
                "document_uuid": document_uuid,
                "locale_content_uuid": locale_content.locale_content_uuid,
                "locale": locale_content.locale,
                "content_hash": content_hash_value,
                "source_type": source_type,
                "source_ref": source_ref,
                "source_hash": source_hash,
                "actor": actor["principal"],
            },
            actor=actor,
        )
        return row, True


__all__ = ["ContentVersionPGRepository"]
