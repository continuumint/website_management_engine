# -*- coding: utf-8 -*-
"""E-08 improvement/operations reads (frozen contract): GEO
observation, content insight, enhancement proposal, github repository
and domain assignment lists. All reads run inside the caller's RLS
tenant scope and return exactly what was recorded."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo


def resolve_geo_observation_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("geo_observation").list(info, **kwargs)


def resolve_content_insight_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("content_insight").list(info, **kwargs)


def resolve_enhancement_proposal_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("enhancement_proposal").list(info, **kwargs)


def resolve_github_repository_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("github_repository").list(info, **kwargs)


def resolve_domain_assignment_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("domain_assignment").list(info, **kwargs)


__all__ = [
    "resolve_geo_observation_list",
    "resolve_content_insight_list",
    "resolve_enhancement_proposal_list",
    "resolve_github_repository_list",
    "resolve_domain_assignment_list",
]
