# -*- coding: utf-8 -*-
from __future__ import print_function

__author__ = "bibow"

from graphene import DateTime, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class StateTransitionType(ObjectType):
    partition_key = String()
    transition_uuid = String()
    site_uuid = String()
    entity_type = String()
    entity_uuid = String()
    from_state = String()
    to_state = String()
    trigger = String()
    actor_kind = String()
    actor_principal = String()
    correlation_id = String()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class StateTransitionListType(ListObjectType):
    state_transition_list = List(StateTransitionType)


__all__ = ["StateTransitionType", "StateTransitionListType"]
