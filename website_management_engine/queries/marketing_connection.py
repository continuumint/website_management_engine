#!/usr/bin/python
# -*- coding: utf-8 -*-
"""MarketingConnection reads: recorded evidence only (plan §6)."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.marketing_connection import MarketingConnectionListType


def resolve_marketing_connections_by_site(
    info: Any, **kwargs: Dict[str, Any]
) -> MarketingConnectionListType:
    return get_repo("marketing_connection").list(info, **kwargs)


__all__ = ["resolve_marketing_connections_by_site"]
