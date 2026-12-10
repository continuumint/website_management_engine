# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Field, Int, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType

from ..types.engine_error import EngineErrorType


class MutationPayload(ObjectType):
    """Shared payload root: every mutation can fail with a structured
    error (frozen contract) while success carries the domain fields."""

    error = Field(EngineErrorType)


class TenantType(ObjectType):
    partition_key = String()
    tenant_uuid = String()
    tenant_name = String()
    gateway_endpoint_id = String()
    gateway_part_id = String()
    status = String()
    hmac_secret_ref = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class TenantListType(ListObjectType):
    tenant_list = List(TenantType)


__all__ = ["TenantType", "TenantListType", "MutationPayload"]
