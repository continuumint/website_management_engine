# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, Int, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class LeadHandoffType(ObjectType):
    """Exactly the plan §4.1 attributes plus identity/recovery columns.

    No contact-PII field exists here by construction (E-PII-01).
    """

    partition_key = String()
    handoff_uuid = String()
    session_uuid = String()
    site_uuid = String()
    marketing_connection_uuid = String()
    submission_key = String()
    confirmed_payload_hmac = String()
    consent_policy_version = String()
    remote_receipt_reference = String()
    recovery_state = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class LeadHandoffListType(ListObjectType):
    lead_handoff_list = List(LeadHandoffType)


__all__ = ["LeadHandoffType", "LeadHandoffListType"]
