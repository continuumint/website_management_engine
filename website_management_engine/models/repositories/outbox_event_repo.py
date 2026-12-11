# -*- coding: utf-8 -*-
"""OutboxEvent repository (S2-3).

``append_outbox`` inserts without committing: the mutation (or writing
repository) appends it inside the same transaction as the domain
change and issues the single commit, making domain change, audit row,
and outbox event atomic (plan §7). No broker exists here; dispatch is
later work, not a mutation concern.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any, Optional, Tuple

from sqlalchemy.orm import Session

from ..postgresql.outbox_event import OutboxEventModel
from ...types.outbox_event import OutboxEventListType, OutboxEventType
from ...utils.crypto import canonical_json, content_hash
from .pg_base import PGEntityRepository


class OutboxEventPGRepository(PGEntityRepository):
    model_class = OutboxEventModel
    key_attribute = "event_uuid"
    type_class = OutboxEventType
    list_type_class = OutboxEventListType
    list_field_name = "outbox_event_list"
    entity_name = "outbox_event"
    LIST_FILTERS = ("operation", "status", "subject_uuid")


    def append_outbox(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: Optional[str],
        operation: str,
        subject_type: str,
        subject_uuid: str,
        payload: dict,
        actor: dict,
    ) -> Any:
        """Append one dedupe-scoped outbox row to an open transaction.

        Dedupe key scope: partition + operation + subject hash +
        payload hash. Same content replaying maps to the same key; the
        unique constraint makes duplicate concurrent appends fail the
        transaction instead of double-emitting.
        """
        dedupe_key, subject_hash, payload_hash = dedupe_key_for(
            operation=operation,
            subject_type=subject_type,
            subject_uuid=subject_uuid,
            payload=payload,
        )
        with session.begin_nested():
            existing = (
                session.query(OutboxEventModel)
                .filter(
                    OutboxEventModel.partition_key == partition_key,
                    OutboxEventModel.dedupe_key == dedupe_key,
                )
                .one_or_none()
            )
            if existing is not None:
                return existing
            now = datetime.datetime.now(datetime.timezone.utc)
            row = OutboxEventModel(
                partition_key=partition_key,
                event_uuid=uuid4().hex,
                site_uuid=site_uuid,
                operation=operation,
                subject_type=subject_type,
                subject_uuid=subject_uuid,
                subject_hash=subject_hash,
                dedupe_key=dedupe_key,
                payload_hash=payload_hash,
                payload=payload,
                status="pending",
                attempts=0,
                created_by=actor["principal"],
                created_at=now,
                updated_by=actor["principal"],
                updated_at=now,
            )
            session.add(row)
        return row

    def exists_with_dedupe(
        self,
        *,
        partition_key: str,
        operation: str,
        subject_type: str,
        subject_uuid: str,
        payload: dict,
    ) -> bool:
        """Whether this exact emit already exists (dedupe-aware check)."""
        dedupe_key, _subject_hash, _payload_hash = dedupe_key_for(
            operation=operation,
            subject_type=subject_type,
            subject_uuid=subject_uuid,
            payload=payload,
        )
        return (
            self._session()
            .query(OutboxEventModel)
            .filter(
                OutboxEventModel.partition_key == partition_key,
                OutboxEventModel.dedupe_key == dedupe_key,
            )
            .first()
            is not None
        )


def dedupe_key_for(
    *, operation: str, subject_type: str, subject_uuid: str, payload: dict
) -> tuple:
    """One dedupe scheme, shared by append and read paths."""
    subject_hash = content_hash(
        {"subject_type": subject_type, "subject_uuid": subject_uuid}
    )
    payload_hash = content_hash(payload)
    dedupe_key = f"{operation}#{subject_hash}#{payload_hash[:16]}"
    return dedupe_key, subject_hash, payload_hash


__all__ = ["OutboxEventPGRepository"]
