# -*- coding: utf-8 -*-
"""importShadowContent (frozen contract): pinned-commit shadow import,
repeatable by construction (E-05).

The batch is identified by tenant, site, source type, pinned commit
and source hash. Re-importing an already-applied commit is a replay:
no duplicate batches, collections, documents or versions. Provenance
(pinned commit and source hash) travels on the batch row and on every
version snapshot the import creates."""
from __future__ import print_function

from typing import Any, List

from graphene import Boolean, Field, JSONString, List as GList, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.decision_request import ImportBatchType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import TENANT_SCOPE_INVALID, EngineError
from .common import error_payload


class ImportShadowContent(Mutation):
    import_batch = Field(ImportBatchType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        source_type = String(required=False)
        source_ref = String(required=False)
        pinned_commit = String(required=True)
        source_hash = String(required=True)
        documents = GList(JSONString, required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "ImportShadowContent":
        try:
            actor = authorize(info, "importShadowContent")
            partition = actor["partition_key"]
            site_row = get_repo("site").get(
                partition_key=partition, site_uuid=str(kwargs["site_uuid"])
            )
            if site_row is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"site {kwargs['site_uuid']!r} does not exist in this "
                    "tenant partition",
                )
            documents = [
                dict(entry or {}) for entry in (kwargs["documents"] or [])
            ]
            if not documents:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    "importShadowContent needs at least one document entry",
                )
            from ..utils.rls import set_rls_context

            session = Config.db_session
            set_rls_context(session, partition)
            batch, replayed = get_repo("import_batch").apply_import(
                session,
                partition_key=partition,
                site_uuid=site_row["site_uuid"],
                source_type=str(kwargs.get("source_type") or "git"),
                source_ref=kwargs.get("source_ref"),
                pinned_commit=str(kwargs["pinned_commit"]),
                source_hash=str(kwargs["source_hash"]),
                documents=documents,
                actor=actor,
            )
            return ImportShadowContent(
                import_batch=get_repo("import_batch").get_type(info, batch),
                replayed=replayed,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return ImportShadowContent(error=error_payload(exc))


__all__ = ["ImportShadowContent"]
