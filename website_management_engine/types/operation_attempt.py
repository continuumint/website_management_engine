# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class OperationAttemptType(ObjectType):
    partition_key = String()
    attempt_uuid = String()
    site_uuid = String()
    operation = String()
    subject_type = String()
    subject_uuid = String()
    dedupe_key = String()
    status = String()
    lease_owner = String()
    lease_expires_at = DateTime()
    fence = Int()
    retry_count = Int()
    deadline_at = DateTime()
    last_error = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class OperationAttemptListType(ListObjectType):
    operation_attempt_list = List(OperationAttemptType)


__all__ = ["OperationAttemptType", "OperationAttemptListType"]
