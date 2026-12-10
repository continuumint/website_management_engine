# -*- coding: utf-8 -*-
"""createSite (frozen contract): register one Git-authoritative website
(S2-1). ``authority_mode`` is fixed to the architecture §15.2 value; a
site's active configuration is set later by activateAssistantConfig."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any
from uuid import uuid4

from graphene import List as GList, Field, Mutation, String

from ..models.repositories import get_repo
from ..types.engine_error import EngineErrorType
from ..types.site import SiteType
from ..utils.actors import authorize
from ..utils.errors import CONFLICT, EngineError
from .common import error_payload

SUPPORTED_AUTHORITY_MODES = ("git-shadow",)
FALLBACK_LOCALES = ("en",)


class CreateSite(Mutation):
    site = Field(SiteType)
    error = Field(EngineErrorType)

    class Arguments:
        origin = String(required=True)
        allowed_locales = GList(String, required=False)
        source_locale = String(required=False)
        authority_mode = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateSite":
        try:
            actor = authorize(info, "createSite")
            partition = actor["partition_key"]
            site_repo = get_repo("site")
            tenant_repo = get_repo("tenant")
            tenant = tenant_repo.find_by_partition(partition)
            if tenant is None:
                raise EngineError(
                    CONFLICT,
                    "no tenant provisioned for this gateway partition; "
                    "call createTenant first",
                )
            origin = str(kwargs["origin"]).strip().rstrip("/")
            if not origin:
                raise EngineError(CONFLICT, "origin is required")
            authority_mode = str(kwargs.get("authority_mode") or "git-shadow")
            if authority_mode not in SUPPORTED_AUTHORITY_MODES:
                raise EngineError(
                    CONFLICT,
                    f"authority_mode {authority_mode!r} is unsupported "
                    f'(architecture §15.2: {" / ".join(SUPPORTED_AUTHORITY_MODES)})',
                )
            locales = list(kwargs.get("allowed_locales") or FALLBACK_LOCALES)
            source_locale = str(kwargs.get("source_locale") or locales[0])
            if source_locale not in locales:
                raise EngineError(
                    CONFLICT,
                    "source_locale must be one of allowed_locales",
                )
            existing_row = site_repo.get_row_by_origin(partition, origin)
            if existing_row is not None:
                return CreateSite(
                    site=site_repo.get_type(info, existing_row), error=None
                )
            site_repo.insert_update(
                info,
                partition_key=partition,
                site_uuid=uuid4().hex,
                tenant_uuid=tenant["tenant_uuid"],
                origin=origin,
                allowed_locales=locales,
                source_locale=source_locale,
                authority_mode=authority_mode,
                updated_by=actor["principal"],
            )
            return CreateSite(
                site=site_repo.get_type(
                    info, site_repo.get_row_by_origin(partition, origin)
                ),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateSite(error=error_payload(exc))


__all__ = ["CreateSite"]
