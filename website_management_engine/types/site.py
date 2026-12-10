# -*- coding: utf-8 -*-
"""GraphQL types for the phase 0–1 entities."""
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class SiteType(ObjectType):
    partition_key = String()
    tenant_uuid = String()
    site_uuid = String()
    origin = String()
    allowed_locales = List(String)
    source_locale = String()
    authority_mode = String()
    active_config_version_uuid = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()

    # Nested reads (resolved by the query module via context-scoped repos).
    active_assistant_config_version = JSONString()


class SiteListType(ListObjectType):
    site_list = List(SiteType)


__all__ = ["SiteType", "SiteListType"]
