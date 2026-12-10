# -*- coding: utf-8 -*-
"""Site repository (S2-1) plus the activateAssistantConfig orchestration.

``activate_config`` runs one committed transaction: previous active
version retired, version set active with approval attribution, site
pointer moved under a revision CAS, audit transition and outbox event
appended.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional

from sqlalchemy import or_

from ..postgresql.site import SiteModel
from ...types.site import SiteListType, SiteType
from .pg_base import PGEntityRepository


class SitePGRepository(PGEntityRepository):
    model_class = SiteModel
    key_attribute = "site_uuid"
    type_class = SiteType
    list_type_class = SiteListType
    list_field_name = "site_list"
    entity_name = "site"
    LIST_FILTERS = ("tenant_uuid", "origin", "authority_mode")

    def get_row_by_origin(self, partition_key: str, origin: str):
        return (
            self._session()
            .query(SiteModel)
            .filter(
                SiteModel.partition_key == partition_key,
                SiteModel.origin == origin,
            )
            .first()
        )

    def get_row_by_origin_or_uuid(self, partition_key: str, site_ref: str):
        """Resolve a site by uuid or by origin (operator-facing ids)."""
        return (
            self._session()
            .query(SiteModel)
            .filter(SiteModel.partition_key == partition_key)
            .filter(
                or_(
                    SiteModel.site_uuid == site_ref,
                    SiteModel.origin == site_ref,
                )
            )
            .first()
        )


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def activate_config(
    session,
    *,
    partition_key: str,
    site_uuid: str,
    config_version_uuid: str,
    actor: dict,
    expected_revision: Optional[int] = None,
):
    """The site's active configuration gate (S2-1, plan §5).

    Pilot gate: an active Marketing connection must be recorded for the
    site; otherwise activation stays blocked with a structured CONFLICT.
    Idempotent: activating the already-active version replays.
    """
    from ..postgresql.assistant_config_version import (
        AssistantConfigVersionModel,
    )
    from ..postgresql.marketing_connection import MarketingConnectionModel
    from ...utils.errors import (
        CONFLICT,
        STALE_SUBJECT,
        TENANT_SCOPE_INVALID,
        EngineError,
    )
    from .outbox_event_repo import OutboxEventPGRepository
    from .state_transition_repo import StateTransitionPGRepository

    site = (
        session.query(SiteModel)
        .filter(
            SiteModel.partition_key == partition_key,
            SiteModel.site_uuid == site_uuid,
        )
        .first()
    )
    if site is None:
        raise EngineError(
            TENANT_SCOPE_INVALID,
            f"site {site_uuid!r} does not exist in this tenant partition",
        )
    if expected_revision is not None and int(expected_revision) != int(
        site.revision or 0
    ):
        raise EngineError(
            STALE_SUBJECT,
            f"site {site_uuid!r} changed since it was read (expected "
            f"revision {expected_revision}, found {site.revision})",
            {"site_uuid": site_uuid},
        )

    version = (
        session.query(AssistantConfigVersionModel)
        .filter(
            AssistantConfigVersionModel.partition_key == partition_key,
            AssistantConfigVersionModel.config_version_uuid
            == config_version_uuid,
        )
        .first()
    )
    if version is None or version.site_uuid != site_uuid:
        raise EngineError(
            TENANT_SCOPE_INVALID,
            "config version does not exist in this tenant partition or "
            "is not owned by this site",
        )
    if version.status == "active":
        return site, version, True

    gate = (
        session.query(MarketingConnectionModel)
        .filter(
            MarketingConnectionModel.partition_key == partition_key,
            MarketingConnectionModel.site_uuid == site_uuid,
            MarketingConnectionModel.status == "active",
        )
        .first()
    )
    if gate is None:
        raise EngineError(
            CONFLICT,
            "pilot gate unmet: no active Marketing connection recorded "
            "for this site; activation stays blocked until the gate is "
            "recorded (plan §5)",
        )

    previous = site.active_config_version_uuid
    if previous and previous != config_version_uuid:
        prior = (
            session.query(AssistantConfigVersionModel)
            .filter(
                AssistantConfigVersionModel.partition_key == partition_key,
                AssistantConfigVersionModel.config_version_uuid == previous,
            )
            .first()
        )
        if prior is not None and prior.status == "active":
            prior.status = "retired"
            prior.revision = int(prior.revision or 0) + 1
            prior.updated_by = actor["principal"]
            prior.updated_at = _now()

    now = _now()
    version.status = "active"
    version.approved_at = now
    version.approved_by = actor["principal"]
    version.revision = int(version.revision or 0) + 1
    version.updated_by = actor["principal"]
    version.updated_at = now
    site.active_config_version_uuid = config_version_uuid
    site.revision = int(site.revision or 0) + 1
    site.updated_by = actor["principal"]
    site.updated_at = now

    StateTransitionPGRepository().append_transition(
        session,
        partition_key=partition_key,
        site_uuid=site_uuid,
        entity_type="assistant_config_version",
        entity_uuid=config_version_uuid,
        from_state="draft",
        to_state="active",
        trigger="activateAssistantConfig",
        actor=actor,
        correlation_id=config_version_uuid,
    )
    OutboxEventPGRepository().append_outbox(
        session,
        partition_key=partition_key,
        site_uuid=site_uuid,
        operation="assistant_config.activated",
        subject_type="assistant_config_version",
        subject_uuid=config_version_uuid,
        payload={
            "site_uuid": site_uuid,
            "config_version_uuid": config_version_uuid,
        },
        actor=actor,
    )
    session.commit()
    return site, version, False


__all__ = ["SitePGRepository", "activate_config"]
