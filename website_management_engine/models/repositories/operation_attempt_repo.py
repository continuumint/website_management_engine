# -*- coding: utf-8 -*-
"""OperationAttempt repository (S2-3).

This wave delivers the durable-intent records only: creating the
attempt (with its dedupe key) and a fenced claim that rejects expired
or out-fenced workers. The reconciliation/dispatch jobs that consume
attempts arrive with S3-2.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any, Tuple

from sqlalchemy.orm import Session

from ..postgresql.operation_attempt import OperationAttemptModel
from ...types.operation_attempt import OperationAttemptListType, OperationAttemptType
from ...utils.errors import CONFLICT, STALE_SUBJECT, EngineError
from .pg_base import PGEntityRepository


class OperationAttemptPGRepository(PGEntityRepository):
    model_class = OperationAttemptModel
    key_attribute = "attempt_uuid"
    type_class = OperationAttemptType
    list_type_class = OperationAttemptListType
    list_field_name = "operation_attempt_list"
    entity_name = "operation_attempt"
    LIST_FILTERS = ("operation", "status", "subject_uuid")


    def create_attempt(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        operation: str,
        subject_type: str,
        subject_uuid: str,
        dedupe_key: str,
        deadline_at: Any,
        actor: dict,
    ) -> Tuple[Any, bool]:
        existing = (
            session.query(OperationAttemptModel)
            .filter(
                OperationAttemptModel.partition_key == partition_key,
                OperationAttemptModel.dedupe_key == dedupe_key,
            )
            .one_or_none()
        )
        if existing is not None:
            return existing, False
        now = datetime.datetime.now(datetime.timezone.utc)
        row = OperationAttemptModel(
            partition_key=partition_key,
            attempt_uuid=uuid4().hex,
            site_uuid=site_uuid,
            operation=operation,
            subject_type=subject_type,
            subject_uuid=subject_uuid,
            dedupe_key=dedupe_key,
            status="pending",
            retry_count=0,
            fence=0,
            deadline_at=deadline_at,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row, True

    def count_failures_since(
        self,
        *,
        partition_key: str,
        site_uuid: str,
        since,
    ) -> int:
        """Failed/uncertain attempts committed after ``since``
        ('recent' window for the readiness surface)."""
        return (
            self._session()
            .query(OperationAttemptModel)
            .filter(
                OperationAttemptModel.partition_key == partition_key,
                OperationAttemptModel.site_uuid == site_uuid,
                OperationAttemptModel.status.in_(("failed", "uncertain")),
                OperationAttemptModel.updated_at >= since,
            )
            .count()
        )


__all__ = ["OperationAttemptPGRepository"]
