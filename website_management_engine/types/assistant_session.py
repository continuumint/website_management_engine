# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class AssistantSessionType(ObjectType):
    partition_key = String()
    session_uuid = String()
    site_uuid = String()
    config_version_uuid = String()
    # Only the hash is ever exposed; the opaque token is never stored.
    token_hash = String()
    owner_principal = String()
    status = String()
    expires_at = DateTime()
    expired_at = DateTime()
    bounded_task_refs = JSONString()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class AssistantSessionListType(ListObjectType):
    assistant_session_list = List(AssistantSessionType)


__all__ = ["AssistantSessionType", "AssistantSessionListType"]
