# -*- coding: utf-8 -*-
"""ReleaseItem repository (E-06): immutable manifest lines bound to
exact content versions."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any

from sqlalchemy.orm import Session

from ..postgresql.release_item import ReleaseItemModel
from ...types.release import ReleaseItemListType, ReleaseItemType
from .pg_base import PGEntityRepository


class ReleaseItemPGRepository(PGEntityRepository):
    model_class = ReleaseItemModel
    key_attribute = "item_uuid"
    type_class = ReleaseItemType
    list_type_class = ReleaseItemListType
    list_field_name = "release_item_list"
    entity_name = "release_item"
    LIST_FILTERS = ("manifest_uuid", "item_type", "subject_uuid")
    order_column = "item_index"

    def append_item(
        self,
        session: Session,
        *,
        partition_key: str,
        manifest_uuid: str,
        item_index: int,
        item_type: str,
        subject_uuid: str,
        subject_hash: str,
        exact_version: str,
        actor: dict,
    ) -> Any:
        now = datetime.datetime.now(datetime.timezone.utc)
        row = ReleaseItemModel(
            partition_key=partition_key,
            item_uuid=uuid4().hex,
            manifest_uuid=manifest_uuid,
            item_index=item_index,
            item_type=item_type,
            subject_uuid=subject_uuid,
            subject_hash=subject_hash,
            exact_version=exact_version,
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row


__all__ = ["ReleaseItemPGRepository"]
