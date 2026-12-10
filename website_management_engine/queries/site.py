#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Site reads (plan §5 Sites/configuration group)."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.site import SiteListType, SiteType


def resolve_site(info: Any, **kwargs: Dict[str, Any]):
    """site(siteUuid) with the active configuration projection."""
    site = get_repo("site").resolve_single(info, **kwargs)
    if site is None:
        return None
    site.active_assistant_config_version = None
    if site.active_config_version_uuid:
        version = get_repo("assistant_config_version").get(
            partition_key=info.context.get("partition_key"),
            config_version_uuid=site.active_config_version_uuid,
        )
        if version:
            site.active_assistant_config_version = version
    return site


def resolve_site_list(info: Any, **kwargs: Dict[str, Any]) -> SiteListType:
    return get_repo("site").list(info, **kwargs)


__all__ = ["resolve_site", "resolve_site_list"]
