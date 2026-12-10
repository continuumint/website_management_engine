# -*- coding: utf-8 -*-
"""Lead-handoff recovery and session lifecycle (plan §7 / S2-2).

The state machine is the encoded domain: a transition table a single
``assert_transition`` gate consults, not scattered conditionals in each
mutation.

States are the plan §7 spelling: ``Prepared`` -> ``Submitting`` ->
``Received | PendingReconciliation | Failed``, with ``Cancelled`` and
the explicit safe recovery ``Failed -> Prepared``. ``Received`` and
``Cancelled`` are terminal.

``Prepared -> Prepared``-style replays are handled as idempotent no-ops
by the mutations, not by the transition table.
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Dict, FrozenSet, Mapping

from .errors import INVALID_TRANSITION, EngineError

HANDOFF_STATES = (
    "Prepared",
    "Submitting",
    "Received",
    "PendingReconciliation",
    "Failed",
    "Cancelled",
)

HANDOFF_ALLOWED: Mapping[str, FrozenSet[str]] = {
    "Prepared": frozenset({"Submitting", "Cancelled"}),
    "Submitting": frozenset(
        {"Received", "PendingReconciliation", "Failed"}
    ),
    "PendingReconciliation": frozenset({"Received", "Failed"}),
    "Failed": frozenset({"Prepared"}),
    "Received": frozenset(),
    "Cancelled": frozenset(),
}

SESSION_STATES = ("active", "expired")
SESSION_ALLOWED: Mapping[str, FrozenSet[str]] = {
    "active": frozenset({"expired"}),
    "expired": frozenset(),
}


def assert_transition(
    allowed: Mapping[str, FrozenSet[str]],
    current: str,
    target: str,
    domain: str,
) -> None:
    """Raise ``INVALID_TRANSITION`` unless ``current -> target`` is legal."""
    if current == target:
        # Same-state writes are idempotent replays, gated by the caller.
        return
    if current not in allowed or target not in allowed.get(current, frozenset()):
        raise EngineError(
            INVALID_TRANSITION,
            f"{domain}: {current} -> {target} is not a permitted transition "
            f"(plan §7)",
            {"from": current, "to": target},
        )


__all__ = [
    "HANDOFF_STATES",
    "HANDOFF_ALLOWED",
    "SESSION_STATES",
    "SESSION_ALLOWED",
    "assert_transition",
]
