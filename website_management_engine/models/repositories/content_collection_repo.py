# -*- coding: utf-8 -*-
"""ContentCollection repository (E-05)."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4

from ..postgresql.content_collection import ContentCollectionModel
from ...types.content import ContentCollectionListType, ContentCollectionType
from .pg_base import PGEntityRepository


class ContentCollectionPGRepository(PGEntityRepository):
    model_class = ContentCollectionModel
    key_attribute = "collection_uuid"
    type_class = ContentCollectionType
    list_type_class = ContentCollectionListType
    list_field_name = "content_collection_list"
    entity_name = "content_collection"
    LIST_FILTERS = ("site_uuid", "slug", "source")

    def get_by_slug(self, partition_key: str, site_uuid: str, slug: str):
        return (
            self._session()
            .query(ContentCollectionModel)
            .filter(
                ContentCollectionModel.partition_key == partition_key,
                ContentCollectionModel.site_uuid == site_uuid,
                ContentCollectionModel.slug == slug,
            )
            .first()
        )

    def insert(
        self,
        session,
        *,
        partition_key: str,
        site_uuid: str,
        name: str,
        slug: str,
        source: str,
        actor: dict,
    ):
        now = datetime.datetime.now(datetime.timezone.utc)
        row = ContentCollectionModel(
            partition_key=partition_key,
            collection_uuid=uuid4().hex,
            site_uuid=site_uuid,
            name=name,
            slug=slug,
            source=source,
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row


__all__ = ["ContentCollectionPGRepository"]
