# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class MonitoringEventType(ObjectType):
    partition_key = String()
    event_uuid = String()
    site_uuid = String()
    trigger = String()
    subject_type = String()
    subject_hash = String()
    generation = Int()
    detail = JSONString()
    status = String()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class MonitoringEventListType(ListObjectType):
    monitoring_event_list = List(MonitoringEventType)


__all__ = ["MonitoringEventType", "MonitoringEventListType"]
