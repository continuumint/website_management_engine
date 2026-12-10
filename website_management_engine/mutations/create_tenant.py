# -*- coding: utf-8 -*-
"""createTenant (frozen contract): provision the tenant for the calling
gateway partition (S2-1).

The tenant's gateway identity comes from the gateway context only; the
mutation accepts no partition argument. A repeated call in the same
partition replays the existing tenant (idempotent provisioning)."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any
from uuid import uuid4

from graphene import Boolean, Field, Mutation, String

from ..models.repositories import get_repo
from ..types.engine_error import EngineErrorType
from ..types.tenant import TenantType
from ..utils.actors import authorize
from .common import error_payload


class CreateTenant(Mutation):
    tenant = Field(TenantType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        tenant_name = String(required=True)
        # Secret *reference*; key material is resolved separately.
        hmac_secret_ref = String(required=True)
        status = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "CreateTenant":
        try:
            actor = authorize(info, "createTenant")
            partition_key = actor["partition_key"]
            context = getattr(info, "context", None) or {}
            repo = get_repo("tenant")
            existing_row = repo.get_row_by_partition(partition_key)
            if existing_row is not None:
                return CreateTenant(
                    tenant=repo.get_type(info, existing_row),
                    replayed=True,
                    error=None,
                )
            repo.create_tenant(
                info,
                partition_key=partition_key,
                tenant_uuid=uuid4().hex,
                tenant_name=str(kwargs["tenant_name"]).strip(),
                gateway_endpoint_id=str(context.get("endpoint_id") or ""),
                gateway_part_id=str(context.get("part_id") or ""),
                status=str(kwargs.get("status") or "active"),
                hmac_secret_ref=str(kwargs["hmac_secret_ref"]).strip(),
                updated_by=actor["principal"],
            )
            return CreateTenant(
                tenant=repo.get_type(
                    info, repo.get_row_by_partition(partition_key)
                ),
                replayed=False,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return CreateTenant(error=error_payload(exc))


__all__ = ["CreateTenant"]
