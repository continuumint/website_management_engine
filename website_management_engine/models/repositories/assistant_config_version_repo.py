# -*- coding: utf-8 -*-
"""AssistantConfigVersion repository (S2-1).

Content columns are frozen once the row leaves ``draft``; this
repository refuses content updates on non-draft rows regardless of
caller, so immutability does not depend on mutation discipline.
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict, Optional

from ..postgresql.assistant_config_version import AssistantConfigVersionModel
from ...types.assistant_config_version import (
    AssistantConfigVersionListType,
    AssistantConfigVersionType,
)
from ...utils.errors import CONFLICT, EngineError
from .pg_base import PGEntityRepository

_IMMUTABLE_WRITE_KEYS = frozenset(
    {
        "partition_key",
        "config_version_uuid",
        "status",
        "approved_at",
        "approved_by",
        "updated_by",
        "expected_revision",
    }
)


class AssistantConfigVersionPGRepository(PGEntityRepository):
    model_class = AssistantConfigVersionModel
    key_attribute = "config_version_uuid"
    type_class = AssistantConfigVersionType
    list_type_class = AssistantConfigVersionListType
    list_field_name = "assistant_config_version_list"
    entity_name = "assistant_config_version"
    LIST_FILTERS = ("site_uuid", "status")


    def next_version_no(self, partition_key: str, site_uuid: str) -> int:
        current = (
            self._session()
            .query(AssistantConfigVersionModel.version_no)
            .filter(
                AssistantConfigVersionModel.partition_key == partition_key,
                AssistantConfigVersionModel.site_uuid == site_uuid,
            )
            .order_by(AssistantConfigVersionModel.version_no.desc())
            .first()
        )
        return (current[0] if current else 0) + 1

    def insert_update(self, info: Any, **kwargs: Any) -> Optional[Dict[str, Any]]:
        partition_key = kwargs.get("partition_key")
        key_value = kwargs.get(self.key_attribute)
        row = (
            self._get_row(partition_key, key_value)
            if (partition_key and key_value)
            else None
        )
        if row is not None and str(row.status) != "draft":
            content_keys = set(kwargs) - _IMMUTABLE_WRITE_KEYS
            if content_keys:
                raise EngineError(
                    CONFLICT,
                    "assistant configuration version is immutable once "
                    "approved; write a new version instead",
                    {"content_keys": sorted(content_keys)},
                )
        return super().insert_update(info, **kwargs)

    def latest_row_for_site(self, partition_key: str, site_uuid: str) -> Any:
        return (
            self._session()
            .query(AssistantConfigVersionModel)
            .filter(
                AssistantConfigVersionModel.partition_key == partition_key,
                AssistantConfigVersionModel.site_uuid == site_uuid,
            )
            .order_by(AssistantConfigVersionModel.version_no.desc())
            .first()
        )


__all__ = ["AssistantConfigVersionPGRepository"]
