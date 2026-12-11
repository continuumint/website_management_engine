# -*- coding: utf-8 -*-
"""GraphQL surface types for E-07 measurement (plan §4): authorized
analytics property mappings and recorded metric snapshot evidence."""
from __future__ import print_function

__author__ = "bibow"

from graphene import Boolean, DateTime, Int, JSONString, List, ObjectType, String
from silvaengine_dynamodb_base import ListObjectType


class AnalyticsConnectionType(ObjectType):
    partition_key = String()
    connection_uuid = String()
    site_uuid = String()
    source = String()
    property_ref = String()
    # A reference, never a secret value (plan §4).
    credential_ref = String()
    mapping_notes = JSONString()
    duplicate_window_hours = Int()
    status = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class AnalyticsConnectionListType(ListObjectType):
    analytics_connection_list = List(AnalyticsConnectionType)


class MetricsSnapshotType(ObjectType):
    partition_key = String()
    snapshot_uuid = String()
    site_uuid = String()
    analytics_connection_uuid = String()
    source = String()
    window_start = DateTime()
    window_end = DateTime()
    timezone = String()
    data = JSONString()
    complete = Boolean()
    missing_sources = List(String)
    snapshot_hash = String()
    revision = Int()
    created_by = String()
    created_at = DateTime()
    updated_by = String()
    updated_at = DateTime()


class MetricsSnapshotListType(ListObjectType):
    metrics_snapshot_list = List(MetricsSnapshotType)


__all__ = [
    "AnalyticsConnectionType",
    "AnalyticsConnectionListType",
    "MetricsSnapshotType",
    "MetricsSnapshotListType",
]
