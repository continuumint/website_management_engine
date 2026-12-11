# -*- coding: utf-8 -*-
"""MonitoringEvent repository (S2-3): detect, never approve.

Writes are append-once with generation dedupe; no mutation flips a
system status by writing here. Subject identifiers are hashes.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any, Optional, Tuple

from sqlalchemy.orm import Session

from ..postgresql.monitoring_event import MonitoringEventModel
from ...types.monitoring_event import MonitoringEventListType, MonitoringEventType
from ...utils.crypto import content_hash
from .pg_base import PGEntityRepository


class MonitoringEventPGRepository(PGEntityRepository):
    model_class = MonitoringEventModel
    key_attribute = "event_uuid"
    type_class = MonitoringEventType
    list_type_class = MonitoringEventListType
    list_field_name = "monitoring_event_list"
    entity_name = "monitoring_event"
    LIST_FILTERS = ("site_uuid", "status", "trigger", "subject_type")


    def log_event(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: Optional[str],
        trigger: str,
        subject_type: str,
        subject: str,
        detail: dict,
        actor: dict,
        generation: int = 0,
    ) -> Tuple[Any, bool]:
        subject_hash = content_hash(subject)[:64]
        existing = (
            session.query(MonitoringEventModel)
            .filter(
                MonitoringEventModel.partition_key == partition_key,
                MonitoringEventModel.subject_hash == subject_hash,
                MonitoringEventModel.trigger == trigger,
                MonitoringEventModel.generation == generation,
            )
            .one_or_none()
        )
        if existing is not None:
            return existing, False
        now = datetime.datetime.now(datetime.timezone.utc)
        row = MonitoringEventModel(
            partition_key=partition_key,
            event_uuid=uuid4().hex,
            site_uuid=site_uuid,
            trigger=trigger,
            subject_type=subject_type,
            subject_hash=subject_hash,
            generation=generation,
            detail=detail,
            status="open",
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row, True

    def count_for_site(
        self,
        *,
        partition_key: str,
        site_uuid: str,
        status: Optional[str] = None,
    ) -> int:
        """Aggregate over recorded events; status-only counts (the
        readiness surface never exposes detail payloads)."""
        query = (
            self._session()
            .query(MonitoringEventModel)
            .filter(
                MonitoringEventModel.partition_key == partition_key,
                MonitoringEventModel.site_uuid == site_uuid,
            )
        )
        if status:
            query = query.filter(MonitoringEventModel.status == status)
        return query.count()

__all__ = ["MonitoringEventPGRepository"]
