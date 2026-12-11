# -*- coding: utf-8 -*-
"""E-07 measurement mutations (plan §4 Measurement row / §9 E-ANA-01):

createAnalyticsConnection — authorized property mapping. The
credential is stored as a reference only; a value that looks like
inline secret material is refused (CONFLICT) and nothing is stored.
One mapping per (site, source, property_ref): the identical mapping
replays.

recordMetricsSnapshot — aggregate, non-PII evidence. PII-shaped keys
or values (contact-like token keys, values carrying an e-mail-like
string) are rejected up front and nothing is written. ``complete``
and ``missing_sources`` persist exactly as recorded: an incomplete
snapshot must name its missing sources, and missing/stale sources are
never backfilled to values of any kind — unavailability stays
explicit (E-ANA-01); snapshot records carry no interpretation, the
reading of the evidence lives elsewhere.
"""
from __future__ import print_function

import datetime
import json
import re
from typing import Any, List, Optional
from graphene import Boolean, DateTime, Field, Int, JSONString, List as GList, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.measurement import (
    AnalyticsConnectionType,
    MetricsSnapshotType,
)
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import CONFLICT, FORBIDDEN, TENANT_SCOPE_INVALID, EngineError
from ..utils.rls import set_rls_context
from .common import error_payload

# Key tokens that make a recorded metric field contact-level personal
# data. Exact-key rules apply to "name"; the unambiguous contact-class
# tokens apply anywhere in the key so renames/decorations cannot slip
# a contact field past the boundary.
_PII_EXACT_KEY_TOKENS = frozenset({"name"})
_PII_KEY_TOKENS = frozenset(
    {
        "email",
        "emails",
        "passphrase",
        "passphrases",
        "password",
        "passwords",
        "secret",
        "phone",
        "phones",
        "transcript",
        "transcripts",
        "address",
    }
)
_EMAIL_IN_VALUE = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
_KEY_SPLIT = re.compile(r"[^0-9a-zA-Z]+")


def _key_tokens(key: str) -> List[str]:
    return [t for t in _KEY_SPLIT.split(str(key).lower().strip()) if t]


def find_pii_paths(node: Any) -> List[str]:
    """Dotted paths of PII-shaped keys or values inside recorded data."""
    offending: List[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                child_path = f"{path}.{key}" if path else str(key)
                tokens = _key_tokens(key)
                lowered = str(key).lower().strip()
                flagged = (
                    lowered in _PII_EXACT_KEY_TOKENS
                    or bool(tokens) and tokens[-1] in _PII_KEY_TOKENS
                    or any(t in _PII_KEY_TOKENS for t in tokens)
                )
                if flagged:
                    offending.append(child_path)
                walk(item, child_path)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")
        elif isinstance(value, str) and _EMAIL_IN_VALUE.search(value):
            offending.append(path)

    walk(node, "")
    return offending


def _parse_window(value: Any, label: str) -> Optional[datetime.datetime]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        parsed = value
    else:
        raw = str(value).strip()
        normalized = raw.replace("Z", "+00:00") if raw.endswith("Z") else raw
        try:
            parsed = datetime.datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise EngineError(
                CONFLICT, f"{label} is not a valid ISO-8601 datetime: {raw!r}"
            ) from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.timezone.utc)
    return parsed


class CreateAnalyticsConnection(Mutation):
    analytics_connection = Field(AnalyticsConnectionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        source = String(required=True)
        property_ref = String(required=True)
        credential_ref = String(required=True)
        mapping_notes = JSONString(required=False)
        duplicate_window_hours = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateAnalyticsConnection":
        try:
            actor = authorize(info, "createAnalyticsConnection")
            partition = actor["partition_key"]
            site_uuid = str(kwargs["site_uuid"])
            session = Config.db_session
            set_rls_context(session, partition)
            repo = get_repo("analytics_connection")
            row, created = repo.create_connection(
                session,
                partition_key=partition,
                site_uuid=site_uuid,
                source=kwargs["source"],
                property_ref=kwargs["property_ref"],
                credential_ref=kwargs["credential_ref"],
                mapping_notes=kwargs.get("mapping_notes"),
                duplicate_window_hours=kwargs.get("duplicate_window_hours"),
                actor=actor,
            )
            return CreateAnalyticsConnection(
                analytics_connection=repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateAnalyticsConnection(error=error_payload(exc))


class RecordMetricsSnapshot(Mutation):
    metrics_snapshot = Field(MetricsSnapshotType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        analytics_connection_uuid = String(required=True)
        source = String(required=True)
        window_start = DateTime(required=False)
        window_end = DateTime(required=False)
        timezone = String(required=True)
        data = JSONString(required=True)
        complete = Boolean(required=True)
        missing_sources = GList(String, required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RecordMetricsSnapshot":
        try:
            actor = authorize(info, "recordMetricsSnapshot")
            partition = actor["partition_key"]
            site_uuid = str(kwargs["site_uuid"])
            session = Config.db_session
            set_rls_context(session, partition)
            repo = get_repo("metrics_snapshot")
            connection_repo = get_repo("analytics_connection")
            connection = connection_repo.authorize_snapshot_source(
                partition, site_uuid, str(kwargs["analytics_connection_uuid"]),
                str(kwargs["source"]),
            )
            data = kwargs["data"]
            if not isinstance(data, dict):
                raise EngineError(
                    CONFLICT, "data must be a JSON object of aggregate fields"
                )
            pii_paths = find_pii_paths(data)
            if pii_paths:
                raise EngineError(
                    CONFLICT,
                    "metrics data carries PII-shaped fields; only "
                    "aggregate, non-PII data may be recorded",
                    {"fields": pii_paths[:10]},
                )
            complete = bool(kwargs["complete"])
            missing_sources = [
                str(s).strip()
                for s in (kwargs["missing_sources"] or [])
                if str(s).strip()
            ]
            if complete and missing_sources:
                raise EngineError(
                    CONFLICT,
                    "a complete snapshot cannot name missing sources; "
                    "record complete=false with the missing sources "
                    "kept explicit",
                )
            if not complete and not missing_sources:
                raise EngineError(
                    CONFLICT,
                    "an incomplete snapshot must name its missing "
                    "sources; unavailable data is never silently "
                    "dropped or zeroed (E-ANA-01)",
                )
            window_start = _parse_window(
                kwargs.get("window_start"), "window_start"
            )
            window_end = _parse_window(kwargs.get("window_end"), "window_end")
            if window_start and window_end and window_start > window_end:
                raise EngineError(
                    CONFLICT, "window_start must not be after window_end"
                )
            timezone = str(kwargs["timezone"]).strip()
            if not timezone:
                raise EngineError(CONFLICT, "timezone must be non-empty")
            row, created = repo.record_snapshot(
                session,
                partition_key=partition,
                site_uuid=site_uuid,
                connection=connection,
                source=str(kwargs["source"]),
                window_start=window_start,
                window_end=window_end,
                timezone=timezone,
                data=data,
                complete=complete,
                missing_sources=missing_sources,
                actor=actor,
            )
            return RecordMetricsSnapshot(
                metrics_snapshot=repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RecordMetricsSnapshot(error=error_payload(exc))


__all__ = [
    "CreateAnalyticsConnection",
    "RecordMetricsSnapshot",
    "find_pii_paths",
]
