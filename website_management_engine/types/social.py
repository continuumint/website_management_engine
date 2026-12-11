# -*- coding: utf-8 -*-
"""GraphQL surface types for E-09 social publications (plan §4): person
provisioned account connections, drafts, frozen versions, fenced
publications and their append-only observations."""
from __future__ import print_function

__author__ = "bibow"

from graphene import Boolean, DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class SocialAccountConnectionType(ObjectType):
    partition_key = String()
    connection_uuid = String()
    site_uuid = String()
    tenant_uuid = String()
    platform = String()
    account_handle = String()
    credential_ref = String()
    mapping_notes = JSONString()
    status = String()
    linked_by = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class SocialAccountConnectionListType(ListObjectType):
    social_account_connection_list = List(SocialAccountConnectionType)


class SocialPostDraftType(ObjectType):
    partition_key = String()
    draft_uuid = String()
    site_uuid = String()
    tenant_uuid = String()
    platform = String()
    body = String()
    media_refs = List(String)
    link_metadata = JSONString()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class SocialPostDraftListType(ListObjectType):
    social_post_draft_list = List(SocialPostDraftType)


class SocialPostVersionType(ObjectType):
    partition_key = String()
    version_uuid = String()
    draft_uuid = String()
    site_uuid = String()
    tenant_uuid = String()
    platform = String()
    body = String()
    media_refs = List(String)
    link_metadata = JSONString()
    post_hash = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class SocialPostVersionListType(ListObjectType):
    social_post_version_list = List(SocialPostVersionType)


class SocialPublicationType(ObjectType):
    partition_key = String()
    publication_uuid = String()
    version_uuid = String()
    draft_uuid = String()
    site_uuid = String()
    destination = String()
    platform = String()
    post_hash = String()
    status = String()
    outcome = String()
    provider_refs = List(String)
    observation_evidence = JSONString()
    fence_token = String()
    fence_token_hash = String()
    reconciliation = JSONString()
    lease_seconds = Int()
    lease_expires_at = DateTime()
    started_by = String()
    completed_at = DateTime()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class SocialPublicationListType(ListObjectType):
    social_publication_list = List(SocialPublicationType)


class SocialPublicationObservationType(ObjectType):
    partition_key = String()
    observation_uuid = String()
    publication_uuid = String()
    site_uuid = String()
    result = String()
    provider_refs = List(String)
    observation = JSONString()
    observation_hash = String()
    recorded_by = String()
    revision = Int()
    created_at = DateTime()


class SocialPublicationObservationListType(ListObjectType):
    social_publication_observation_list = List(SocialPublicationObservationType)


__all__ = [
    "SocialAccountConnectionType",
    "SocialAccountConnectionListType",
    "SocialPostDraftType",
    "SocialPostDraftListType",
    "SocialPostVersionType",
    "SocialPostVersionListType",
    "SocialPublicationType",
    "SocialPublicationListType",
    "SocialPublicationObservationType",
    "SocialPublicationObservationListType",
]
