#!/usr/bin/python
# -*- coding: utf-8 -*-
"""StateTransition reads: the append-only lifecycle audit log."""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict

from ..models.repositories import get_repo
from ..types.state_transition import StateTransitionListType


def resolve_state_transitions_by_subject(
    info: Any, **kwargs: Dict[str, Any]
) -> StateTransitionListType:
    kwargs.setdefault("page_number", 1)
    return get_repo("state_transition").list(info, **kwargs)


__all__ = ["resolve_state_transitions_by_subject"]
