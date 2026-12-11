# -*- coding: utf-8 -*-
"""GraphQL type for the siteReadiness projection (S3-1).

Every field is computed from stored rows at read time; none is a
persisted flag and none defaults to green (plan §6). The operator
health fields surface MonitoringEvent / OperationAttempt aggregates
only — triggers and counts, never detail payloads, so no PII can
leak through the readiness surface (E-PII-01).
"""
from __future__ import print_function
from graphene import Boolean, ID, Int, List, NonNull, ObjectType, String


class SiteReadinessType(ObjectType):
    # Contract site projection.
    site_id = ID(required=True)
    # draft / active / expired, derived from the site's config-version
    # pointer and the recorded version status (mapping documented in
    # queries/site_readiness.py).
    config_version_state = String(required=True)
    # missing / blocked / active, from recorded MarketingConnection rows.
    marketing_connection_state = String(required=True)
    # True only when recorded readiness_evidence certifies the
    # local-only intake capability on an active connection.
    intake_certified = Boolean(required=True)
    # Named open pilot gates; absent evidence always names its gate.
    open_gates = List(NonNull(String), required=True)
    expired_sessions = Int(required=True)
    pending_reconciliations = Int(required=True)
    # Operator health (MonitoringEvent / OperationAttempt aggregates).
    open_monitoring_events = Int(required=True)
    recent_failed_attempts = Int(required=True)


__all__ = ["SiteReadinessType"]
