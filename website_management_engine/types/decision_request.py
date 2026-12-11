# -*- coding: utf-8 -*-
"""GraphQL surface types for ImportBatch and human review
(DecisionRequest / ApprovalDecision / HumanAction) (E-05)."""
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class ImportBatchType(ObjectType):
    partition_key = String()
    batch_uuid = String()
    site_uuid = String()
    source_type = String()
    source_ref = String()
    pinned_commit = String()
    source_hash = String()
    document_count = Int()
    status = String()
    dedupe_key = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ImportBatchListType(ListObjectType):
    import_batch_list = List(ImportBatchType)


class DecisionRequestType(ObjectType):
    partition_key = String()
    request_uuid = String()
    site_uuid = String()
    subject_type = String()
    subject_uuid = String()
    subject_hash = String()
    request_type = String()
    requested_by = String()
    status = String()
    resolved_decision_uuid = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class DecisionRequestListType(ListObjectType):
    decision_request_list = List(DecisionRequestType)


class ApprovalDecisionType(ObjectType):
    partition_key = String()
    decision_uuid = String()
    site_uuid = String()
    request_uuid = String()
    subject_type = String()
    subject_uuid = String()
    subject_hash = String()
    action = String()
    destination = String()
    decided_by = String()
    actor_kind = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class ApprovalDecisionListType(ListObjectType):
    approval_decision_list = List(ApprovalDecisionType)


class HumanActionType(ObjectType):
    partition_key = String()
    action_uuid = String()
    site_uuid = String()
    action_type = String()
    subject_type = String()
    subject_uuid = String()
    subject_hash = String()
    actor_principal = String()
    actor_kind = String()
    details = JSONString()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class HumanActionListType(ListObjectType):
    human_action_list = List(HumanActionType)


__all__ = [
    "ImportBatchType",
    "ImportBatchListType",
    "DecisionRequestType",
    "DecisionRequestListType",
    "ApprovalDecisionType",
    "ApprovalDecisionListType",
    "HumanActionType",
    "HumanActionListType",
]
