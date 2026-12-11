# -*- coding: utf-8 -*-
"""GraphQL surface types for E-06 release integrity (plan §4): release
manifests, their items, check runs, fenced deploy runs, provider
deployment observations, and webhook receipts."""
from __future__ import print_function

__author__ = "bibow"

from graphene import Boolean, DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class ReleaseManifestType(ObjectType):
    partition_key = String()
    manifest_uuid = String()
    site_uuid = String()
    target_uuid = String()
    title = String()
    status = String()
    manifest_hash = String()
    item_count = Int()
    frozen_by = String()
    frozen_at = DateTime()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ReleaseManifestListType(ListObjectType):
    release_manifest_list = List(ReleaseManifestType)


class ReleaseItemType(ObjectType):
    partition_key = String()
    item_uuid = String()
    manifest_uuid = String()
    item_index = Int()
    item_type = String()
    subject_uuid = String()
    subject_hash = String()
    exact_version = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ReleaseItemListType(ListObjectType):
    release_item_list = List(ReleaseItemType)


class CheckRunType(ObjectType):
    partition_key = String()
    check_uuid = String()
    manifest_uuid = String()
    site_uuid = String()
    check_type = String()
    status = String()
    result = JSONString()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class CheckRunListType(ListObjectType):
    check_run_list = List(CheckRunType)


class DeployRunType(ObjectType):
    partition_key = String()
    deploy_run_uuid = String()
    manifest_uuid = String()
    site_uuid = String()
    target_uuid = String()
    manifest_hash = String()
    status = String()
    outcome = String()
    evidence = JSONString()
    fence_token = String()
    fence_token_hash = String()
    lease_seconds = Int()
    lease_expires_at = DateTime()
    started_by = String()
    started_at = DateTime()
    completed_at = DateTime()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class DeployRunListType(ListObjectType):
    deploy_run_list = List(DeployRunType)


class ProviderDeploymentType(ObjectType):
    partition_key = String()
    provider_uuid = String()
    deploy_run_uuid = String()
    observation_hash = String()
    observation = JSONString()
    signature = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ProviderDeploymentListType(ListObjectType):
    provider_deployment_list = List(ProviderDeploymentType)


class WebhookReceiptType(ObjectType):
    partition_key = String()
    receipt_uuid = String()
    deploy_run_uuid = String()
    source = String()
    payload_hash = String()
    signature = String()
    verified = Boolean()
    payload = JSONString()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class WebhookReceiptListType(ListObjectType):
    webhook_receipt_list = List(WebhookReceiptType)


class DeploymentTargetType(ObjectType):
    partition_key = String()
    target_uuid = String()
    site_uuid = String()
    provider = String()
    account_ref = String()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class DeploymentTargetListType(ListObjectType):
    deployment_target_list = List(DeploymentTargetType)


__all__ = [
    "ReleaseManifestType",
    "ReleaseManifestListType",
    "ReleaseItemType",
    "ReleaseItemListType",
    "CheckRunType",
    "CheckRunListType",
    "DeployRunType",
    "DeployRunListType",
    "ProviderDeploymentType",
    "ProviderDeploymentListType",
    "WebhookReceiptType",
    "WebhookReceiptListType",
    "DeploymentTargetType",
    "DeploymentTargetListType",
]
