# -*- coding: utf-8 -*-
"""Artifact repository (E-07, phase 5): deterministic generated output.

``put_artifact`` dedupes on (site, kind, locale, content hash): the
same content regenerates to the same row (``replayed``), different
content generates a new row. Provenance (generating policy + exact
content versions) is validated against the partition before any write.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, List, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.artifact import ARTIFACT_KINDS, ArtifactModel
from ..postgresql.content_version import ContentVersionModel
from ..postgresql.translation_policy import TranslationPolicyVersionModel
from ...types.locales_seo import ArtifactListType, ArtifactType
from ...utils.crypto import content_hash
from ...utils.errors import CONFLICT, TENANT_SCOPE_INVALID, EngineError
from .pg_base import PGEntityRepository


class ArtifactPGRepository(PGEntityRepository):
    model_class = ArtifactModel
    key_attribute = "artifact_uuid"
    type_class = ArtifactType
    list_type_class = ArtifactListType
    list_field_name = "artifact_list"
    entity_name = "artifact"
    LIST_FILTERS = ("site_uuid", "kind", "locale")

    @staticmethod
    def dedupe_key_for(kind: str, locale: Optional[str], content_hash: str) -> str:
        return f"{kind}|{locale or ''}|{content_hash}"

    def find_by_dedupe(
        self, partition_key: str, site_uuid: str, dedupe_key: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(ArtifactModel)
            .filter(
                ArtifactModel.partition_key == partition_key,
                ArtifactModel.site_uuid == site_uuid,
                ArtifactModel.dedupe_key == dedupe_key,
            )
            .first()
        )

    def get_type(self, info: Any, row: Any) -> Any:
        from ..postgresql.base import normalize_row

        data = normalize_row(row)
        if data is None:
            return None
        data.pop("dedupe_key", None)
        return self.type_class(**data)

    def content_hash_for(self, content: str) -> str:
        return content_hash(content)

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def put_artifact(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        kind: str,
        locale: Optional[str],
        generated_from_policy_uuid: Optional[str],
        generated_from_content_version_uuids: List[str],
        content: str,
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Validate lineage references, dedupe on
        (kind, locale, content hash), insert otherwise. Returns
        (row, created)."""
        if kind not in ARTIFACT_KINDS:
            raise EngineError(
                CONFLICT,
                f"artifact kind must be one of {ARTIFACT_KINDS}; got "
                f"{kind!r}",
            )
        version_uuids = [str(v) for v in generated_from_content_version_uuids or []]
        if not version_uuids:
            raise EngineError(
                CONFLICT,
                "an artifact must record the content versions it was "
                "generated from (source-version lineage)",
            )
        existing_versions = (
            session.query(ContentVersionModel.version_uuid)
            .filter(
                ContentVersionModel.partition_key == partition_key,
                ContentVersionModel.site_uuid == site_uuid,
                ContentVersionModel.version_uuid.in_(version_uuids),
            )
            .all()
        )
        known = {row[0] for row in existing_versions}
        unknown = sorted(set(version_uuids) - known)
        if unknown:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                "provenance references content versions that do not "
                f"exist for site {site_uuid!r}: {', '.join(unknown[:5])}",
                {"unknown": unknown},
            )
        policy_uuid = None
        if generated_from_policy_uuid:
            policy_uuid = str(generated_from_policy_uuid)
            policy = (
                session.query(TranslationPolicyVersionModel)
                .filter(
                    TranslationPolicyVersionModel.partition_key
                    == partition_key,
                    TranslationPolicyVersionModel.site_uuid == site_uuid,
                    TranslationPolicyVersionModel.policy_uuid == policy_uuid,
                )
                .first()
            )
            if policy is None:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"provenance references translation policy "
                    f"{policy_uuid!r}, which does not exist for site "
                    f"{site_uuid!r}",
                )

        content_digest = self.content_hash_for(content)
        dedupe_key = self.dedupe_key_for(kind, locale, content_digest)
        existing = self.find_by_dedupe(partition_key, site_uuid, dedupe_key)
        if existing is not None:
            return existing, False

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = ArtifactModel(
            partition_key=partition_key,
            artifact_uuid=uuid4().hex,
            site_uuid=site_uuid,
            kind=kind,
            locale=locale,
            generated_from_policy_uuid=policy_uuid,
            generated_from_content_version_uuids=version_uuids,
            content=content,
            content_hash=content_digest,
            dedupe_key=dedupe_key,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["ArtifactPGRepository"]
