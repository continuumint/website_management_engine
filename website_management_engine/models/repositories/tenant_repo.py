# -*- coding: utf-8 -*-
"""Tenant repository (S2-1): one tenant per gateway partition."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict, Optional

from ..postgresql.base import normalize_row
from ..postgresql.tenant import TenantModel
from ...types.tenant import TenantListType, TenantType
from .pg_base import PGEntityRepository


class TenantPGRepository(PGEntityRepository):
    model_class = TenantModel
    key_attribute = "tenant_uuid"
    type_class = TenantType
    list_type_class = TenantListType
    list_field_name = "tenant_list"
    entity_name = "tenant"
    LIST_FILTERS = ("status",)
    def get_row_by_partition(self, partition_key: str) -> Any:
        return (
            self._session()
            .query(TenantModel)
            .filter(TenantModel.partition_key == partition_key)
            .first()
        )

    def insert_update(self, info: Any, **kwargs: Any) -> None:
        raise ValueError(
            "Tenant rows are provisioned by the createTenant mutation, "
            "which enforces one tenant per gateway partition. Use "
            "create_tenant(info, **kwargs)."
        )

    def find_by_partition(self, partition_key: str) -> Optional[Dict[str, Any]]:
        from ..postgresql.base import normalize_row

        row = self.get_row_by_partition(partition_key)
        return normalize_row(row) if row else None


    def create_tenant(self, info: Any, **kwargs: Any) -> Optional[Dict[str, Any]]:
        return super().insert_update(info, **kwargs)


__all__ = ["TenantPGRepository"]
