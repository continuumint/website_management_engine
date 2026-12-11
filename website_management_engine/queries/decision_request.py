#!/usr/bin/python
# -*- coding: utf-8 -*-
"""Decision request reads (frozen contract: decisionRequestList). The
list is the decision history surface: pending and decided requests
with their bound subject hash."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.decision_request import DecisionRequestListType


def resolve_decision_request_list(
    info: Any, **kwargs: Dict[str, Any]
) -> DecisionRequestListType:
    return get_repo("decision_request").list(info, **kwargs)


__all__ = ["resolve_decision_request_list"]
