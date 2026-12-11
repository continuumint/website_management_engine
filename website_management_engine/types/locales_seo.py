# -*- coding: utf-8 -*-
"""GraphQL surface types for E-07 locales/SEO (plan §4): versioned
translation policies and deterministic generated artifacts."""
from __future__ import print_function

__author__ = "bibow"

from graphene import Boolean, DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class TranslationPolicyVersionType(ObjectType):
    partition_key = String()
    policy_uuid = String()
    site_uuid = String()
    version = Int()
    required_locales = List(String)
    optional_locales = List(String)
    stale_after_hours = Int()
    status = String()
    superseded_by_uuid = String()
    # Required-locale completeness fields the frozen read exposes.
    required_locale_count = Int()
    optional_locale_count = Int()
    has_required_locales = Boolean()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class TranslationPolicyVersionListType(ListObjectType):
    translation_policy_version_list = List(TranslationPolicyVersionType)


class ArtifactType(ObjectType):
    partition_key = String()
    artifact_uuid = String()
    site_uuid = String()
    kind = String()
    locale = String()
    generated_from_policy_uuid = String()
    generated_from_content_version_uuids = List(String)
    # Content hashes and generated output are not secrets (plan §4:
    # deterministic generated output); the content itself stays
    # available to renderers through this surface.
    content_hash = String()
    content = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ArtifactListType(ListObjectType):
    artifact_list = List(ArtifactType)


__all__ = [
    "TranslationPolicyVersionType",
    "TranslationPolicyVersionListType",
    "ArtifactType",
    "ArtifactListType",
]
