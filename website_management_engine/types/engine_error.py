# -*- coding: utf-8 -*-
"""Structured error payload (frozen contract: error { code message })."""
from __future__ import print_function

__author__ = "bibow"

from graphene import Enum, Field, ObjectType, String

from ..utils.errors import ENGINE_ERROR_CODES, EngineError

ErrorCode = Enum(
    "ErrorCode",
    [(code, code) for code in ENGINE_ERROR_CODES],
)


class EngineErrorType(ObjectType):
    """A structured mutation failure surfaced as a payload field."""

    code = ErrorCode(required=True)
    message = String(required=True)


def error_from_engine_error(exc: EngineError) -> EngineErrorType:
    return EngineErrorType(code=ErrorCode[exc.code], message=exc.message)


__all__ = ["ErrorCode", "EngineErrorType", "error_from_engine_error"]
