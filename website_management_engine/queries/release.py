#!/usr/bin/python
# -*- coding: utf-8 -*-
"""E-06 release integrity reads (frozen contract): releaseManifest,
releaseManifestList, releaseItemsByManifest, deployRunsByManifest.
All reads run inside the caller's RLS tenant scope."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo


def resolve_release_manifest(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("release_manifest").resolve_single(
        info, manifest_uuid=kwargs.get("manifest_uuid")
    )


def resolve_release_manifest_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("release_manifest").list(info, **kwargs)


def resolve_release_items_by_manifest(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("release_item").list(info, **kwargs)


def resolve_deploy_runs_by_manifest(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("deploy_run").list(info, **kwargs)


__all__ = [
    "resolve_release_manifest",
    "resolve_release_manifest_list",
    "resolve_release_items_by_manifest",
    "resolve_deploy_runs_by_manifest",
]
