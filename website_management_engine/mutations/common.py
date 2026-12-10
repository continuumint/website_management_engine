# -*- coding: utf-8 -*-
"""Shared mutation plumbing: structured-error payload conversion.

Every mutation catches :class:`EngineError` and returns its own payload
carrying ``error { code message }`` (the frozen structured-payload
contract). Unexpected exceptions are re-raised as server faults.
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Any

from ..types.engine_error import EngineErrorType, error_from_engine_error
from ..utils.errors import EngineError


def error_payload(exc: Exception) -> Any:
    if isinstance(exc, EngineError):
        return error_from_engine_error(exc)
    raise exc


__all__ = ["error_payload", "EngineErrorType", "EngineError"]
