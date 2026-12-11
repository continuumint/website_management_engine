# -*- coding: utf-8 -*-
"""E-07 locales/SEO mutations (plan §4 Locale/SEO row):

putTranslationPolicyVersion — versioned locale policy with
current-pointer semantics. Each put inserts the next immutable version
row and supersedes the previous pointer in one commit; the CAS runs on
the caller's ``expected_revision`` against the live current row's
revision (STALE_SUBJECT on mismatch or when expectedRevision claims a
policy that no longer/never exists).

putArtifact — deterministic generated output (sitemap, llms.txt,
hreflang). Dedupes on (site, kind, locale, content hash): identical
regeneration replays the same row, edited content freezes a new row.
Provenance (generating policy and exact content versions) is recorded
and validated against the partition — generated FROM, never derived
from guesswork (source-version lineage).
"""
from __future__ import print_function

from typing import Any

from graphene import Boolean, Field, List as GList, Mutation, Int, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.locales_seo import (
    ArtifactType,
    TranslationPolicyVersionType,
)
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.rls import set_rls_context
from .common import error_payload


class PutTranslationPolicyVersion(Mutation):
    translation_policy_version = Field(TranslationPolicyVersionType)
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        required_locales = GList(String, required=True)
        optional_locales = GList(String, required=True)
        stale_after_hours = Int(required=False)
        expected_revision = Int(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "PutTranslationPolicyVersion":
        try:
            actor = authorize(info, "putTranslationPolicyVersion")
            partition = actor["partition_key"]
            site_uuid = str(kwargs["site_uuid"])
            session = Config.db_session
            set_rls_context(session, partition)
            repo = get_repo("translation_policy_version")
            row = repo.put_policy_version(
                session,
                partition_key=partition,
                site_uuid=site_uuid,
                required_locales=list(kwargs["required_locales"]),
                optional_locales=list(kwargs["optional_locales"]),
                stale_after_hours=kwargs.get("stale_after_hours"),
                expected_revision=kwargs.get("expected_revision"),
                actor=actor,
            )
            return PutTranslationPolicyVersion(
                translation_policy_version=repo.get_type(info, row),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return PutTranslationPolicyVersion(error=error_payload(exc))


class PutArtifact(Mutation):
    artifact = Field(ArtifactType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        site_uuid = String(required=True)
        kind = String(required=True)
        locale = String(required=False)
        generated_from_policy_uuid = String(required=False)
        generated_from_content_version_uuids = GList(String, required=True)
        content = String(required=True)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "PutArtifact":
        try:
            actor = authorize(info, "putArtifact")
            partition = actor["partition_key"]
            site_uuid = str(kwargs["site_uuid"])
            session = Config.db_session
            set_rls_context(session, partition)
            repo = get_repo("artifact")
            row, created = repo.put_artifact(
                session,
                partition_key=partition,
                site_uuid=site_uuid,
                kind=str(kwargs["kind"]),
                locale=kwargs.get("locale"),
                generated_from_policy_uuid=kwargs.get(
                    "generated_from_policy_uuid"
                ),
                generated_from_content_version_uuids=list(
                    kwargs["generated_from_content_version_uuids"] or []
                ),
                content=str(kwargs["content"]),
                actor=actor,
            )
            return PutArtifact(
                artifact=repo.get_type(info, row),
                replayed=not created,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return PutArtifact(error=error_payload(exc))


__all__ = ["PutArtifact", "PutTranslationPolicyVersion"]
