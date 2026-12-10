# -*- coding: utf-8 -*-
"""Structured error payloads and CLI exit-code mapping (frozen contract).

Errors surface as structured payload fields (``error { code message }``),
not raised GraphQL exceptions. Codes ``FORBIDDEN``, ``STALE_SUBJECT``,
``CONFLICT`` and ``PENDING_RECONCILIATION`` are frozen in the shared
contract; the snapshot adds the S0-2 codes from architecture §13.1.

CLI exit codes (frozen contract): ``0`` success, ``1`` failure, ``2``
blocked on review, ``3`` pending approval, ``4`` pending reconciliation
(an outcome-unknown write awaiting reconciliation, never a plain data
error). Codes ``2``/``3`` are reserved for the human-review decision
surface (E-05); this phase produces only ``0``, ``1`` and ``4``.
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict, Optional

FORBIDDEN = "FORBIDDEN"
STALE_SUBJECT = "STALE_SUBJECT"
CONFLICT = "CONFLICT"
PENDING_RECONCILIATION = "PENDING_RECONCILIATION"
TENANT_SCOPE_INVALID = "TENANT_SCOPE_INVALID"
REVISION_CONFLICT = "REVISION_CONFLICT"
INVALID_TRANSITION = "INVALID_TRANSITION"
TENANT_SECRET_REQUIRED = "TENANT_SECRET_REQUIRED"

ENGINE_ERROR_CODES = (
    FORBIDDEN,
    STALE_SUBJECT,
    CONFLICT,
    PENDING_RECONCILIATION,
    TENANT_SCOPE_INVALID,
    REVISION_CONFLICT,
    INVALID_TRANSITION,
    TENANT_SECRET_REQUIRED,
)

# Reserved for later slices: "blocked on review" (exit 2) and "pending
# approval" (exit 3) belong to the human-review decision surface.
EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_BLOCKED_ON_REVIEW = 2
EXIT_PENDING_APPROVAL = 3
EXIT_PENDING_RECONCILIATION = 4

EXIT_CODE_BY_ERROR: Dict[str, int] = {
    FORBIDDEN: EXIT_FAILURE,
    STALE_SUBJECT: EXIT_FAILURE,
    CONFLICT: EXIT_FAILURE,
    TENANT_SCOPE_INVALID: EXIT_FAILURE,
    REVISION_CONFLICT: EXIT_FAILURE,
    INVALID_TRANSITION: EXIT_FAILURE,
    TENANT_SECRET_REQUIRED: EXIT_FAILURE,
    PENDING_RECONCILIATION: EXIT_PENDING_RECONCILIATION,
}


def exit_code_for(error_code: Optional[str]) -> int:
    """Map a structured error code (None = success) to its CLI exit code."""
    if not error_code:
        return EXIT_SUCCESS
    return EXIT_CODE_BY_ERROR.get(error_code, EXIT_FAILURE)


class EngineError(Exception):
    """A guarded-failure carrying a structured error payload."""

    def __init__(
        self,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        if code not in ENGINE_ERROR_CODES:
            raise ValueError(f"Unknown engine error code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


__all__ = [
    "ENGINE_ERROR_CODES",
    "EngineError",
    "exit_code_for",
    "EXIT_SUCCESS",
    "EXIT_FAILURE",
    "EXIT_BLOCKED_ON_REVIEW",
    "EXIT_PENDING_APPROVAL",
    "EXIT_PENDING_RECONCILIATION",
    "FORBIDDEN",
    "STALE_SUBJECT",
    "CONFLICT",
    "PENDING_RECONCILIATION",
    "TENANT_SCOPE_INVALID",
    "REVISION_CONFLICT",
    "INVALID_TRANSITION",
    "TENANT_SECRET_REQUIRED",
]
