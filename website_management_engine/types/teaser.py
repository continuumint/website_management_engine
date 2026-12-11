# -*- coding: utf-8 -*-
"""GraphQL surface type for Teaser (E-05)."""
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class TeaserType(ObjectType):
    partition_key = String()
    teaser_uuid = String()
    site_uuid = String()
    document_uuid = String()
    locale = String()
    headline = String()
    teaser_content = JSONString()
    status = String()
    source = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class TeaserListType(ListObjectType):
    teaser_list = List(TeaserType)


__all__ = ["TeaserType", "TeaserListType"]
