# -*- coding: utf-8 -*-
"""AnalyticsConnection repository (E-07, phase 6).

Authorized property mapping. ``create_connection`` replays the
identical (site, source, property_ref) mapping instead of duplicating
it (``wme_uq_analytics_connection_property``); the credential is
stored as a reference only and validated at the mutation boundary.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
import re
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.analytics_connection import AnalyticsConnectionModel
from ...types.measurement import (
    AnalyticsConnectionListType,
    AnalyticsConnectionType,
)
from ...utils.errors import (
    CONFLICT,
    FORBIDDEN,
    TENANT_SCOPE_INVALID,
    EngineError,
)
from .pg_base import PGEntityRepository

# A credential reference names where the secret lives (a resolver path
# or environment handle). Values that look like inline secret material
# are refused before any write: multi-word text, whitespace, well-known
# token shapes (PEM, AWS access keys, sk-/ghp_ API keys, JWT prefixes)
# and one long unstructured run of identifier characters.
_SECRET_SHAPES = (
    re.compile(r"-----BEGIN"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\."),
    # A single undifferentiated run of 32+ alphanumerics carries no
    # reference structure; that is secret-shaped material.
    re.compile(r"^[A-Za-z0-9]{32,}$"),
    re.compile(r"^[A-Za-z0-9+/_-]{60,}$"),
)


def require_credential_reference(value: str) -> str:
    """Fail CONFLICT when the credential value looks like a secret and
    not like a reference. Long references with reserved characters
    (``://``, ``/``, ``-`` separators) pass."""
    reference = (value or "").strip()
    if not reference:
        raise EngineError(
            CONFLICT, "credential_ref must name a stored secret reference"
        )
    if len(reference) > 255 or any(c.isspace() for c in reference):
        raise EngineError(
            CONFLICT,
            "credential_ref must be a compact reference, not secret "
            "material",
        )
    for pattern in _SECRET_SHAPES:
        if pattern.search(reference):
            raise EngineError(
                CONFLICT,
                "credential_ref looks like inline secret material; "
                "store the secret in the gateway resolver and pass its "
                "reference",
            )
    return reference


class AnalyticsConnectionPGRepository(PGEntityRepository):
    model_class = AnalyticsConnectionModel
    key_attribute = "connection_uuid"
    type_class = AnalyticsConnectionType
    list_type_class = AnalyticsConnectionListType
    list_field_name = "analytics_connection_list"
    entity_name = "analytics_connection"
    LIST_FILTERS = ("site_uuid", "source", "status")

    def find_by_property(
        self, partition_key: str, site_uuid: str, source: str, property_ref: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(AnalyticsConnectionModel)
            .filter(
                AnalyticsConnectionModel.partition_key == partition_key,
                AnalyticsConnectionModel.site_uuid == site_uuid,
                AnalyticsConnectionModel.source == source,
                AnalyticsConnectionModel.property_ref == property_ref,
            )
            .first()
        )
    def authorize_snapshot_source(
        self,
        partition_key: str,
        site_uuid: str,
        connection_uuid: str,
        source: str,
    ) -> Any:
        """Property authorization for snapshot recording: the mapping
        must exist in the partition, be active, belong to the named
        site, and bind exactly the recorded source."""
        row = self._get_row(partition_key, connection_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"analytics connection {connection_uuid!r} does not "
                "exist in this tenant partition",
            )
        if row.site_uuid != site_uuid:
            raise EngineError(
                FORBIDDEN,
                f"analytics connection {connection_uuid!r} is not "
                f"authorized for site {site_uuid!r}",
                {"connection_uuid": connection_uuid},
            )
        if row.status != "active":
            raise EngineError(
                FORBIDDEN,
                f"analytics connection {connection_uuid!r} is not "
                f"active (status {row.status}); an inactive mapping "
                "authorizes no measurement reads",
                {"connection_uuid": connection_uuid, "status": row.status},
            )
        if str(source) != row.source:
            raise EngineError(
                FORBIDDEN,
                f"source {source!r} is not the authorized property "
                f"source for {connection_uuid!r} (bound source "
                f"{row.source!r})",
                {"connection_uuid": connection_uuid},
            )
        return row

    def create_connection(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        source: str,
        property_ref: str,
        credential_ref: str,
        mapping_notes: Optional[dict],
        duplicate_window_hours: Optional[int],
        actor: dict,
    ) -> Tuple[Any, bool]:
        source = str(source).strip()
        property_ref = str(property_ref).strip()
        if not source or not property_ref:
            raise EngineError(
                CONFLICT,
                "source and property_ref must be non-empty",
            )
        credential_ref = require_credential_reference(credential_ref)
        existing = self.find_by_property(
            partition_key, site_uuid, source, property_ref
        )
        if existing is not None:
            return existing, False

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = AnalyticsConnectionModel(
            partition_key=partition_key,
            connection_uuid=uuid4().hex,
            site_uuid=site_uuid,
            source=source,
            property_ref=property_ref,
            credential_ref=credential_ref,
            mapping_notes=mapping_notes,
            duplicate_window_hours=(
                int(duplicate_window_hours)
                if duplicate_window_hours is not None
                else 24
            ),
            status="active",
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["AnalyticsConnectionPGRepository", "require_credential_reference"]
