# -*- coding: utf-8 -*-
"""ImportBatch repository (E-05): pinned-commit shadow import batches.

``apply_import`` runs the whole import in the caller's transaction and
issues the single commit: batch row, collections, documents, drafts,
versions, audit transitions and the outbox event. The tenant/site/
source/commit/source-hash dedupe key makes a repeat import a replay,
not a second batch."""
from __future__ import print_function

import datetime
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.import_batch import ImportBatchModel
from ...types.decision_request import ImportBatchListType, ImportBatchType
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .state_transition_repo import StateTransitionPGRepository


def import_dedupe_key(
    *,
    source_type: str,
    pinned_commit: str,
    source_hash: str,
) -> str:
    """The shared identity of one applied shadow import."""
    return f"shadow#{source_type}#{pinned_commit}#{source_hash[:16]}"


class ImportBatchPGRepository(PGEntityRepository):
    model_class = ImportBatchModel
    key_attribute = "batch_uuid"
    type_class = ImportBatchType
    list_type_class = ImportBatchListType
    list_field_name = "import_batch_list"
    entity_name = "import_batch"
    LIST_FILTERS = ("site_uuid", "source_type", "source_ref", "status", "dedupe_key")

    def find_by_dedupe(
        self,
        partition_key: str,
        dedupe_key: str,
        session: Optional[Session] = None,
    ):
        query = (session or self._session()).query(ImportBatchModel)
        return (
            query.filter(
                ImportBatchModel.partition_key == partition_key,
                ImportBatchModel.dedupe_key == dedupe_key,
            )
            .first()
        )

    def apply_import(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        source_type: str,
        source_ref: Optional[str],
        pinned_commit: str,
        source_hash: str,
        documents: list,
        actor: dict,
    ):
        """Import or replay one shadow batch; returns (batch_row,
        replayed). A stored batch with the same dedupe key returns
        untouched: no duplicate batches, collections, documents or
        versions are created."""
        from ...utils.errors import CONFLICT

        dedupe_key = import_dedupe_key(
            source_type=source_type,
            pinned_commit=pinned_commit,
            source_hash=source_hash,
        )
        existing = self.find_by_dedupe(partition_key, dedupe_key, session=session)
        if existing is not None:
            return existing, True

        from .content_collection_repo import ContentCollectionPGRepository
        from .content_document_repo import ContentDocumentPGRepository
        from .content_version_repo import ContentVersionPGRepository
        from .locale_content_repo import LocaleContentPGRepository

        collection_repo = ContentCollectionPGRepository()
        document_repo = ContentDocumentPGRepository()
        version_repo = ContentVersionPGRepository()
        locale_repo = LocaleContentPGRepository()

        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        provenance_actor = {**actor, "source": "shadow_import"}
        created_documents = 0

        for entry in documents:
            collection = entry.get("collection") or {}
            collection_name = str(collection.get("name") or "imported")
            collection_slug = str(collection.get("slug") or "imported")
            slug = str(entry.get("slug") or "")
            if not slug:
                raise EngineError(
                    CONFLICT,
                    "an imported entry without a slug cannot be placed "
                    "into the content tree",
                )
            locale = str(entry.get("locale") or "en")
            content = dict(entry.get("content") or {})

            collection_row = collection_repo.get_by_slug(
                partition_key, site_uuid, collection_slug
            )
            if collection_row is None:
                collection_row = collection_repo.insert(
                    session,
                    partition_key=partition_key,
                    site_uuid=site_uuid,
                    name=collection_name,
                    slug=collection_slug,
                    source="shadow_import",
                    actor=provenance_actor,
                )
            document_row = document_repo.get_by_collection_slug(
                partition_key, collection_row.collection_uuid, slug
            )
            if document_row is None:
                document_row = document_repo.insert_shadow_document(
                    session,
                    partition_key=partition_key,
                    site_uuid=site_uuid,
                    collection_uuid=collection_row.collection_uuid,
                    slug=slug,
                    title=str(entry.get("title") or slug),
                    locale=locale,
                    content=content,
                    actor=provenance_actor,
                )
                created_documents += 1
                locale_row = None
            locale_row = locale_repo.get_by_document_locale(
                partition_key, document_row.document_uuid, locale,
                session=session,
            )
            if locale_row is None:
                locale_row = locale_repo.insert_draft(
                    session,
                    partition_key=partition_key,
                    site_uuid=site_uuid,
                    document_uuid=document_row.document_uuid,
                    locale=locale,
                    content=content,
                    source="shadow_import",
                    actor=provenance_actor,
                )
            version_repo.create_version(
                session,
                partition_key=partition_key,
                locale_content=locale_row,
                content=content,
                source_type="git_shadow",
                source_ref=source_ref,
                source_hash=source_hash,
                actor=provenance_actor,
            )

        batch = ImportBatchModel(
            partition_key=partition_key,
            batch_uuid=uuid4().hex,
            site_uuid=site_uuid,
            source_type=source_type,
            source_ref=source_ref,
            pinned_commit=pinned_commit,
            source_hash=source_hash,
            document_count=created_documents,
            status="completed",
            dedupe_key=dedupe_key,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(batch)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            entity_type="import_batch",
            entity_uuid=batch.batch_uuid,
            from_state=None,
            to_state="completed",
            trigger="importShadowContent",
            actor=provenance_actor,
            correlation_id=pinned_commit,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            operation="content_shadow_import.imported",
            subject_type="import_batch",
            subject_uuid=batch.batch_uuid,
            payload={
                "site_uuid": site_uuid,
                "source_type": source_type,
                "source_ref": source_ref,
                "pinned_commit": pinned_commit,
                "source_hash": source_hash,
                "document_count": created_documents,
                "actor": principal,
            },
            actor=provenance_actor,
        )
        session.commit()
        return batch, False


__all__ = ["ImportBatchPGRepository", "import_dedupe_key"]

