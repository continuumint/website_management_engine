# -*- coding: utf-8 -*-
"""E-07 measurement reads (frozen contract): analyticsConnectionList
and metricsSnapshotList. Snapshot records carry no interpretation; the
read surface returns exactly what was recorded. All reads run inside
the caller's RLS tenant scope."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo


def resolve_analytics_connection_list(
    info: Any, **kwargs: Dict[str, Any]
) -> Any:
    return get_repo("analytics_connection").list(info, **kwargs)


def resolve_metrics_snapshot_list(info: Any, **kwargs: Dict[str, Any]) -> Any:
    return get_repo("metrics_snapshot").list(info, **kwargs)


__all__ = [
    "resolve_analytics_connection_list",
    "resolve_metrics_snapshot_list",
]
