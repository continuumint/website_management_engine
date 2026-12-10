#!/usr/bin/python
# -*- coding: utf-8 -*-
"""LeadHandoff reads (plan §5 Sessions/handoffs group)."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.lead_handoff import LeadHandoffListType, LeadHandoffType


def resolve_lead_handoff(info: Any, **kwargs: Dict[str, Any]) -> LeadHandoffType:
    return get_repo("lead_handoff").resolve_single(info, **kwargs)


def resolve_lead_handoff_list(
    info: Any, **kwargs: Dict[str, Any]
) -> LeadHandoffListType:
    return get_repo("lead_handoff").list(info, **kwargs)


__all__ = ["resolve_lead_handoff", "resolve_lead_handoff_list"]
