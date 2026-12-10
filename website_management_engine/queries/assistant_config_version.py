#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Assistant configuration reads."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.assistant_config_version import AssistantConfigVersionListType


def resolve_assistant_config_versions_by_site(
    info: Any, **kwargs: Dict[str, Any]
) -> AssistantConfigVersionListType:
    return get_repo("assistant_config_version").list(info, **kwargs)


__all__ = ["resolve_assistant_config_versions_by_site"]
