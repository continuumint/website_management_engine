# -*- coding: utf-8 -*-
"""E-07 locales/SEO reads (frozen contract): translationPolicyForSite
(current pointer) and artifactList. All reads run inside the caller's
RLS tenant scope."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict, Optional

from ..models.postgresql.base import normalize_row
from ..models.repositories import get_repo


def resolve_translation_policy_for_site(
    info: Any, **kwargs: Dict[str, Any]
) -> Optional[Any]:
    """The live current-pointer policy version for a site."""
    repo = get_repo("translation_policy_version")
    partition = info.context.get("partition_key")
    if not partition or not kwargs.get("site_uuid"):
        return None
    row = repo.current_for_site(partition, str(kwargs["site_uuid"]))
    return repo.get_type(info, row) if row else None


def resolve_artifact_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("artifact").list(info, **kwargs)


__all__ = [
    "resolve_translation_policy_for_site",
    "resolve_artifact_list",
]
