# -*- coding: utf-8 -*-
"""activateAssistantConfig (frozen contract): human activation decision
(S2-1).

Approver/operator surface; agent and scheduler principals are denied
structurally (S0-3). Pilot gate: an active Marketing connection must
be recorded for the site. The CAS on the site revision yields
``STALE_SUBJECT`` for lost races."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any

from graphene import Boolean, Field, Int, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..models.repositories.site_repo import activate_config
from ..types.assistant_config_version import AssistantConfigVersionType
from ..types.engine_error import EngineErrorType
from ..types.site import SiteType
from ..utils.actors import authorize
from .common import error_payload


class ActivateAssistantConfig(Mutation):
    site = Field(SiteType)
    assistant_config_version = Field(AssistantConfigVersionType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        config_version_uuid = String(required=True)
        expected_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "ActivateAssistantConfig":
        try:
            actor = authorize(info, "activateAssistantConfig")
            site_row, version_row, replayed = activate_config(
                Config.db_session,
                partition_key=actor["partition_key"],
                site_uuid=str(kwargs["site_uuid"]).strip(),
                config_version_uuid=str(
                    kwargs["config_version_uuid"]
                ).strip(),
                actor=actor,
                expected_revision=kwargs.get("expected_revision"),
            )
            return ActivateAssistantConfig(
                site=get_repo("site").get_type(info, site_row),
                assistant_config_version=get_repo(
                    "assistant_config_version"
                ).get_type(info, version_row),
                replayed=replayed,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return ActivateAssistantConfig(error=error_payload(exc))


__all__ = ["ActivateAssistantConfig"]
