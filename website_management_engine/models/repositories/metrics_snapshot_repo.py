# -*- coding: utf-8 -*-
"""MetricsSnapshot repository (E-07, phase 6): aggregate evidence.

``record_snapshot`` persists the recorded (complete, missing_sources)
pair exactly and replays an identical (connection, source, window,
timezone, data) call onto the existing row via the snapshot hash. No
interpretation, no gap-filling: missing sources are never converted to
values of any kind (plan §9 E-ANA-01).
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.metrics_snapshot import MetricsSnapshotModel
from ...types.measurement import (
    MetricsSnapshotListType,
    MetricsSnapshotType,
)
from ...utils.crypto import content_hash
from ...utils.errors import EngineError
from .pg_base import PGEntityRepository
def snapshot_hash_for(
    *,
    connection_uuid: str,
    source: str,
    window_start: Optional[datetime.datetime],
    window_end: Optional[datetime.datetime],
    timezone: str,
    data: dict,
    complete: bool,
    missing_sources: list,
) -> str:
    return content_hash(
        {
            "connection_uuid": connection_uuid,
            "source": source,
            "window_start": window_start.isoformat() if window_start else None,
            "window_end": window_end.isoformat() if window_end else None,
            "timezone": timezone,
            "data": data,
            "complete": bool(complete),
            "missing_sources": list(missing_sources or []),
        }
    )


class MetricsSnapshotPGRepository(PGEntityRepository):
    model_class = MetricsSnapshotModel
    key_attribute = "snapshot_uuid"
    type_class = MetricsSnapshotType
    list_type_class = MetricsSnapshotListType
    list_field_name = "metrics_snapshot_list"
    entity_name = "metrics_snapshot"
    LIST_FILTERS = ("site_uuid", "source", "analytics_connection_uuid")

    def find_by_hash(
        self, partition_key: str, snapshot_hash: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(MetricsSnapshotModel)
            .filter(
                MetricsSnapshotModel.partition_key == partition_key,
                MetricsSnapshotModel.snapshot_hash == snapshot_hash,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def record_snapshot(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        connection: Any,
        source: str,
        window_start: Optional[datetime.datetime],
        window_end: Optional[datetime.datetime],
        timezone: str,
        data: dict,
        complete: bool,
        missing_sources: list,
        actor: dict,
    ) -> Tuple[Any, bool]:
        digest = snapshot_hash_for(
            connection_uuid=connection.connection_uuid,
            source=source,
            window_start=window_start,
            window_end=window_end,
            timezone=timezone,
            data=data,
            complete=complete,
            missing_sources=missing_sources,
        )
        existing = self.find_by_hash(partition_key, digest)
        if existing is not None:
            return existing, False

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = MetricsSnapshotModel(
            partition_key=partition_key,
            snapshot_uuid=uuid4().hex,
            site_uuid=site_uuid,
            analytics_connection_uuid=connection.connection_uuid,
            source=source,
            window_start=window_start,
            window_end=window_end,
            timezone=timezone,
            data=data,
            complete=bool(complete),
            missing_sources=list(missing_sources or []),
            snapshot_hash=digest,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["MetricsSnapshotPGRepository", "snapshot_hash_for"]
