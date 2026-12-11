#!/usr/bin/python
# -*- coding: utf-8 -*-
"""E-09 social reads (frozen contract): socialPostDraftsBySite,
socialPostVersionsByDraft, socialPublicationsByVersion,
socialAccountsBySite. All reads run inside the caller's RLS tenant
scope."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo


def resolve_social_post_drafts_by_site(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("social_post_draft").list(info, **kwargs)


def resolve_social_post_versions_by_draft(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("social_post_version").list(info, **kwargs)


def resolve_social_publications_by_version(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("social_publication").list(info, **kwargs)


def resolve_social_accounts_by_site(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("social_account_connection").list(info, **kwargs)


__all__ = [
    "resolve_social_post_drafts_by_site",
    "resolve_social_post_versions_by_draft",
    "resolve_social_publications_by_version",
    "resolve_social_accounts_by_site",
]
