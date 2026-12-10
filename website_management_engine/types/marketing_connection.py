# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class MarketingConnectionType(ObjectType):
    partition_key = String()
    connection_uuid = String()
    site_uuid = String()
    mapped_endpoint = String()
    mapped_partition = String()
    contract_version = String()
    allowed_operations = List(String)
    # Recorded evidence only; never a synthesized green indicator.
    readiness_evidence = JSONString()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class MarketingConnectionListType(ListObjectType):
    marketing_connection_list = List(MarketingConnectionType)


__all__ = ["MarketingConnectionType", "MarketingConnectionListType"]
