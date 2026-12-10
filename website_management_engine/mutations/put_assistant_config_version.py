# -*- coding: utf-8 -*-
"""putAssistantConfigVersion (frozen contract): author one immutable
assistant configuration version draft (S2-1).

Person surface (operator/editor). The version becomes immutable once
activated; content fixes after that are new versions."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any
from uuid import uuid4

from graphene import Field, Int, List, Mutation, String
from graphene.types.generic import GenericScalar

from ..models.repositories import get_repo
from ..types.assistant_config_version import AssistantConfigVersionType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from .common import error_payload


class PutAssistantConfigVersion(Mutation):
    assistant_config_version = Field(AssistantConfigVersionType)
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        consent_policy_version = String(required=True)
        model_provider = String(required=True)
        model_name = String(required=True)
        model_terms_version = String(required=True)
        knowledge_scope = GenericScalar(required=False)
        allowed_lead_fields = List(String, required=False)
        allowed_tools = List(String, required=False)
        disclosure = GenericScalar(required=False)
        session_expiry_policy = GenericScalar(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "PutAssistantConfigVersion":
        try:
            actor = authorize(info, "putAssistantConfigVersion")
            partition = actor["partition_key"]
            site_repo = get_repo("site")
            site_row = site_repo.get_row_by_origin_or_uuid(
                partition, kwargs["site_uuid"]
            )
            if site_row is None:
                from ..utils.errors import TENANT_SCOPE_INVALID, EngineError

                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"site {kwargs['site_uuid']!r} does not exist in this "
                    "tenant partition",
                )
            repo = get_repo("assistant_config_version")
            repo.insert_update(
                info,
                partition_key=partition,
                config_version_uuid=uuid4().hex,
                site_uuid=site_row.site_uuid,
                version_no=repo.next_version_no(partition, site_row.site_uuid),
                status="draft",
                knowledge_scope=dict(kwargs.get("knowledge_scope") or {}),
                allowed_lead_fields=list(kwargs.get("allowed_lead_fields") or []),
                allowed_tools=list(kwargs.get("allowed_tools") or []),
                disclosure=dict(kwargs.get("disclosure") or {}),
                consent_policy_version=str(kwargs["consent_policy_version"]).strip(),
                model_provider=str(kwargs["model_provider"]).strip(),
                model_name=str(kwargs["model_name"]).strip(),
                model_terms_version=str(kwargs["model_terms_version"]).strip(),
                session_expiry_policy=dict(
                    kwargs.get("session_expiry_policy") or {}
                ),
                updated_by=actor["principal"],
            )
            return PutAssistantConfigVersion(
                assistant_config_version=repo.get_type(
                    info, repo.latest_row_for_site(partition, site_row.site_uuid)
                ),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return PutAssistantConfigVersion(error=error_payload(exc))


__all__ = ["PutAssistantConfigVersion"]
