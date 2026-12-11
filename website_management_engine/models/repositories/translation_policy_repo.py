# -*- coding: utf-8 -*-
"""TranslationPolicyVersion repository (E-07, phase 5).

``put_policy_version`` is the current-pointer write: every put
validates the caller's expected revision against the live current row
(CAS, STALE_SUBJECT on change), inserts the next version row, and
supersedes the previous pointer in one commit. ``current_for_site``
serves the frozen translationPolicyForSite read.

Policy-pointer seam (plan §7): content/release bindings do not FK to
the policy; the binding holds when the artifact/manifest was generated
from the version that was current at generation time. A policy change
does not retroactively invalidate existing release authorization —
release gating against the current pointer stays a release-surface
concern (E-06 freeze already binds exact content hashes); this
repository only maintains the honest pointer.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, List, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.translation_policy import TranslationPolicyVersionModel
from ...types.locales_seo import (
    TranslationPolicyVersionListType,
    TranslationPolicyVersionType,
)
from ...utils.errors import CONFLICT, STALE_SUBJECT, EngineError
from .pg_base import PGEntityRepository


def _clean_locales(required: List[str], optional: List[str]) -> Tuple[List[str], List[str]]:
    """Boundary-normalized locale sets: non-empty, duplicate-free, and
    disjoint between required and optional (a locale cannot be both)."""
    def _clean(values: List[str], label: str) -> List[str]:
        seen: List[str] = []
        for value in values or []:
            locale = str(value).strip()
            if not locale:
                raise EngineError(
                    CONFLICT, f"{label} locales must be non-empty strings"
                )
            if locale not in seen:
                seen.append(locale)
        return seen

    required = _clean(required, "required")
    optional = _clean(optional, "optional")
    overlap = sorted(set(required) & set(optional))
    if overlap:
        raise EngineError(
            CONFLICT,
            "a locale cannot be both required and optional: "
            + ", ".join(overlap),
        )
    return required, optional


class TranslationPolicyPGRepository(PGEntityRepository):
    model_class = TranslationPolicyVersionModel
    key_attribute = "policy_uuid"
    type_class = TranslationPolicyVersionType
    list_type_class = TranslationPolicyVersionListType
    list_field_name = "translation_policy_version_list"
    entity_name = "translation_policy_version"
    LIST_FILTERS = ("site_uuid", "status")

    def current_for_site(
        self, partition_key: str, site_uuid: str
    ) -> Optional[Any]:
        """The live current-pointer row for a site."""
        return (
            self._session()
            .query(TranslationPolicyVersionModel)
            .filter(
                TranslationPolicyVersionModel.partition_key == partition_key,
                TranslationPolicyVersionModel.site_uuid == site_uuid,
                TranslationPolicyVersionModel.status == "current",
            )
            .order_by(TranslationPolicyVersionModel.version.desc())
            .first()
        )

    def get_type(self, info: Any, row: Any) -> Any:
        data = dict(self._row_data(row) or {})
        data["required_locale_count"] = len(data.get("required_locales") or [])
        data["optional_locale_count"] = len(data.get("optional_locales") or [])
        return self.type_class(**data)

    @staticmethod
    def _row_data(row: Any) -> Any:
        from ..postgresql.base import normalize_row

        return normalize_row(row)

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def put_policy_version(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        required_locales: List[str],
        optional_locales: List[str],
        stale_after_hours: Optional[int],
        expected_revision: Optional[int],
        actor: dict,
    ) -> Any:
        """Insert the next immutable policy version; CAS on the current
        row's revision. The previous current row is superseded in the
        same commit."""
        required, optional = _clean_locales(required_locales, optional_locales)
        if not required:
            raise EngineError(
                CONFLICT,
                "a translation policy requires at least one required "
                "locale",
            )
        current = self.current_for_site(partition_key, site_uuid)
        if current is None:
            if expected_revision is not None:
                raise EngineError(
                    STALE_SUBJECT,
                    "expectedRevision claims a live policy revision but "
                    f"site {site_uuid!r} has no current translation "
                    "policy; the subject is stale",
                )
            version = 1
        else:
            if (
                expected_revision is not None
                and int(expected_revision) != int(current.revision or 0)
            ):
                raise EngineError(
                    STALE_SUBJECT,
                    "translation policy for site "
                    f"{site_uuid!r} changed since it was read (expected "
                    f"revision {expected_revision}, current pointer "
                    f"revision {current.revision}); re-read "
                    "translationPolicyForSite and retry",
                    {
                        "site_uuid": site_uuid,
                        "current_version": current.version,
                        "current_revision": int(current.revision or 0),
                    },
                )
            version = int(current.version) + 1
            current.status = "superseded"
            current.revision = int(current.revision or 0) + 1
            current.updated_by = actor["principal"]
            current.updated_at = datetime.datetime.now(datetime.timezone.utc)

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = TranslationPolicyVersionModel(
            partition_key=partition_key,
            policy_uuid=uuid4().hex,
            site_uuid=site_uuid,
            version=version,
            required_locales=required,
            optional_locales=optional,
            stale_after_hours=stale_after_hours,
            status="current",
            has_required_locales=bool(required),
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        if current is not None:
            current.superseded_by_uuid = row.policy_uuid
        session.commit()
        return row


__all__ = ["TranslationPolicyPGRepository"]
