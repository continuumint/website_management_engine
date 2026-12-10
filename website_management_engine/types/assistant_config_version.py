# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class AssistantConfigVersionType(ObjectType):
    partition_key = String()
    config_version_uuid = String()
    site_uuid = String()
    version_no = Int()
    status = String()
    knowledge_scope = JSONString()
    allowed_lead_fields = List(String)
    allowed_tools = List(String)
    disclosure = JSONString()
    consent_policy_version = String()
    model_provider = String()
    model_name = String()
    model_terms_version = String()
    session_expiry_policy = JSONString()
    approved_at = DateTime()
    approved_by = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class AssistantConfigVersionListType(ListObjectType):
    assistant_config_version_list = List(AssistantConfigVersionType)


__all__ = ["AssistantConfigVersionType", "AssistantConfigVersionListType"]
