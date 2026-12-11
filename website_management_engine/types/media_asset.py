# -*- coding: utf-8 -*-
"""GraphQL surface type for MediaAsset (E-05)."""
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class MediaAssetType(ObjectType):
    partition_key = String()
    asset_uuid = String()
    site_uuid = String()
    asset_type = String()
    source_ref = String()
    content_hash = String()
    source = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class MediaAssetListType(ListObjectType):
    media_asset_list = List(MediaAssetType)


__all__ = ["MediaAssetType", "MediaAssetListType"]
