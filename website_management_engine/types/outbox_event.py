# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class OutboxEventType(ObjectType):
    partition_key = String()
    event_uuid = String()
    site_uuid = String()
    operation = String()
    subject_type = String()
    subject_uuid = String()
    subject_hash = String()
    dedupe_key = String()
    payload_hash = String()
    payload = JSONString()
    status = String()
    attempts = Int()
    dispatched_at = DateTime()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class OutboxEventListType(ListObjectType):
    outbox_event_list = List(OutboxEventType)


__all__ = ["OutboxEventType", "OutboxEventListType"]
