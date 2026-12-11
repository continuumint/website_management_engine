# -*- coding: utf-8 -*-
"""GraphQL surface types for the E-05 content entities."""
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class ContentCollectionType(ObjectType):
    partition_key = String()
    collection_uuid = String()
    site_uuid = String()
    name = String()
    slug = String()
    source = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ContentCollectionListType(ListObjectType):
    content_collection_list = List(ContentCollectionType)


class ContentDocumentType(ObjectType):
    partition_key = String()
    document_uuid = String()
    site_uuid = String()
    collection_uuid = String()
    slug = String()
    title = String()
    document_type = String()
    source = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ContentDocumentListType(ListObjectType):
    content_document_list = List(ContentDocumentType)


class LocaleContentType(ObjectType):
    partition_key = String()
    locale_content_uuid = String()
    site_uuid = String()
    document_uuid = String()
    locale = String()
    status = String()
    content = JSONString()
    source = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class LocaleContentListType(ListObjectType):
    locale_content_list = List(LocaleContentType)


class ContentVersionType(ObjectType):
    partition_key = String()
    version_uuid = String()
    site_uuid = String()
    document_uuid = String()
    locale_content_uuid = String()
    locale = String()
    version_no = Int()
    content_hash = String()
    content = JSONString()
    source_type = String()
    source_ref = String()
    source_hash = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ContentVersionListType(ListObjectType):
    content_version_list = List(ContentVersionType)


__all__ = [
    "ContentCollectionType",
    "ContentCollectionListType",
    "ContentDocumentType",
    "ContentDocumentListType",
    "LocaleContentType",
    "LocaleContentListType",
    "ContentVersionType",
    "ContentVersionListType",
]
