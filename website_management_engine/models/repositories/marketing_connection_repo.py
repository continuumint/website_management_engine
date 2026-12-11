# -*- coding: utf-8 -*-
"""MarketingConnection repository (S2-1).

No committed GraphQL mutation exists for this entity in the frozen
phase-0/1 contract; connections are created by the provisioning path
(``upsert_connection``) and read through the queries surface. Its
readiness projection reflects recorded evidence only.
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Optional

from ..postgresql.marketing_connection import MarketingConnectionModel
from ...types.marketing_connection import (
    MarketingConnectionListType,
    MarketingConnectionType,
)
from .pg_base import PGEntityRepository


class MarketingConnectionPGRepository(PGEntityRepository):
    model_class = MarketingConnectionModel
    key_attribute = "connection_uuid"
    type_class = MarketingConnectionType
    list_type_class = MarketingConnectionListType
    list_field_name = "marketing_connection_list"
    entity_name = "marketing_connection"
    LIST_FILTERS = ("site_uuid", "status", "contract_version")


    def get_active_for_site(
        self, partition_key: str, site_uuid: str
    ) -> Optional[dict]:
        row = (
            self._session()
            .query(MarketingConnectionModel)
            .filter(
                MarketingConnectionModel.partition_key == partition_key,
                MarketingConnectionModel.site_uuid == site_uuid,
                MarketingConnectionModel.status == "active",
            )
            .first()
        )
        return row

    def list_rows_for_site(self, *, partition_key: str, site_uuid: str):
        """All recorded connection rows for a site (readiness input)."""
        return (
            self._session()
            .query(MarketingConnectionModel)
            .filter(
                MarketingConnectionModel.partition_key == partition_key,
                MarketingConnectionModel.site_uuid == site_uuid,
            )
            .order_by(MarketingConnectionModel.created_at.asc())
            .all()
        )

    def _row_to_dict(self, row: Any) -> Optional[dict]:
        from ..postgresql.base import normalize_row

        return normalize_row(row)


__all__ = ["MarketingConnectionPGRepository"]
