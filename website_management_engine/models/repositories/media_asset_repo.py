# -*- coding: utf-8 -*-
"""MediaAsset repository (E-05)."""
from __future__ import print_function

from ..postgresql.media_asset import MediaAssetModel
from ...types.media_asset import (
    MediaAssetListType,
    MediaAssetType,
)
from .pg_base import PGEntityRepository


class MediaAssetPGRepository(PGEntityRepository):
    model_class = MediaAssetModel
    key_attribute = "asset_uuid"
    type_class = MediaAssetType
    list_type_class = MediaAssetListType
    list_field_name = "media_asset_list"
    entity_name = "media_asset"
    LIST_FILTERS = ("site_uuid", "asset_type", "content_hash")


__all__ = ["MediaAssetPGRepository"]
