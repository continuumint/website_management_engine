# -*- coding: utf-8 -*-
"""Shared PostgreSQL repository implementation.

Every per-entity repository subclasses :class:`PGEntityRepository` and
declares its model/type class plus filterable list columns. Each write
commits once; the mutation layer composes the domain write, the audit
row, and the outbox row into a single commit (see
``outbox_event_repo.append_outbox``).
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Dict, Optional

from ..postgresql.base import normalize_row
from ..repositories.base import EntityRepository
from ...handlers.config import Config
from ...utils.errors import STALE_SUBJECT, TENANT_SCOPE_INVALID, EngineError


class PGEntityRepository(EntityRepository):
    model_class = None
    key_attribute: str = ""
    type_class = None
    list_type_class = None
    list_field_name: str = ""
    entity_name: str = ""
    order_column: str = "created_at"

    LIST_FILTERS: tuple = ()

    @property
    def entity_type(self) -> str:
        return self.entity_name

    def _session(self):
        return Config.db_session

    def _get_row(self, partition_key: str, key_value: Any) -> Any:
        return (
            self._session()
            .query(self.model_class)
            .filter(
                self.model_class.partition_key == partition_key,
                getattr(self.model_class, self.key_attribute) == key_value,
            )
            .first()
        )

    def get(self, **keys: Any) -> Optional[Dict[str, Any]]:
        partition_key = keys.get("partition_key")
        key_value = keys.get(self.key_attribute)
        if not partition_key or not key_value:
            return None
        row = self._get_row(partition_key, key_value)
        return normalize_row(row) if row else None

    def count(self, **keys: Any) -> int:
        query = self._session().query(self.model_class)
        partition_key = keys.get("partition_key")
        if partition_key:
            query = query.filter(self.model_class.partition_key == partition_key)
        key_value = keys.get(self.key_attribute)
        if key_value:
            query = query.filter(
                getattr(self.model_class, self.key_attribute) == key_value
            )
        return query.count()

    def list(self, info: Any, **filters: Any) -> Any:
        partition_key = info.context.get("partition_key")
        query = self._session().query(self.model_class).filter(
            self.model_class.partition_key == partition_key
        )
        for column in self.LIST_FILTERS:
            value = filters.get(column)
            if value is not None:
                query = query.filter(getattr(self.model_class, column) == value)
        page_number = max(int(filters.get("page_number") or 1), 1)
        limit = int(filters.get("limit") or 10)
        total = query.count()
        rows = (
            query.order_by(getattr(self.model_class, self.order_column).asc())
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

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def _writeable_columns(self) -> set:
        excluded = {"partition_key", self.key_attribute, "created_at", "created_by"}
        return {c.name for c in self.model_class.__table__.columns} - excluded

    def insert_update(self, info: Any, **kwargs: Any) -> Optional[Dict[str, Any]]:
        partition_key = kwargs.get("partition_key")
        key_value = kwargs.get(self.key_attribute)
        if not partition_key or not key_value:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"{self.entity_type} writes require partition_key and "
                f"{self.key_attribute}",
            )
        session = self._session()
        expected = kwargs.pop("expected_revision", None)
        row = self._get_row(partition_key, key_value)
        if row is None:
            values = {
                column: kwargs[column]
                for column in self._writeable_columns()
                if column in kwargs
            }
            row = self.model_class(
                partition_key=partition_key,
                **{self.key_attribute: key_value},
                created_by=kwargs.get("updated_by", ""),
                created_at=_utcnow(),
                **values,
            )
            session.add(row)
        elif expected is not None and int(expected) != int(row.revision or 0):
            raise EngineError(
                STALE_SUBJECT,
                f"{self.entity_type} {key_value!r} changed since it was "
                f"read (expected revision {expected}, found {row.revision})",
                {self.key_attribute: str(key_value)},
            )
        for column in self._writeable_columns():
            if column in kwargs:
                setattr(row, column, kwargs[column])
        if kwargs.get("updated_by"):
            row.updated_by = kwargs["updated_by"]
        row.updated_at = _utcnow()
        if hasattr(row, "revision"):
            row.revision = int(row.revision or 0) + 1
        session.commit()
        return normalize_row(row)

    def delete(self, info: Any, **kwargs: Any) -> bool:
        return False

    # ------------------------------------------------------------------
    # Type projection
    # ------------------------------------------------------------------

    def get_type(self, info: Any, row: Any) -> Any:
        data = normalize_row(row)
        if data is None:
            return None
        return self.type_class(**data)

    def resolve_single(self, info: Any, **kwargs: Any) -> Any:
        partition_key = info.context.get("partition_key")
        key_value = kwargs.get(self.key_attribute)
        if not partition_key or not key_value:
            return None
        row = self._get_row(partition_key, key_value)
        return self.get_type(info, row) if row else None


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)
