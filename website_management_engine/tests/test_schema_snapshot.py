# -*- coding: utf-8 -*-
"""S0-2 snapshot contract: byte-deterministic snapshot over the frozen
phase-0/1 mutation and structured-error surface."""
from __future__ import annotations

import hashlib
import pathlib

import pytest
from graphql import print_schema

from website_management_engine import WebsiteManagementEngine

pytestmark = pytest.mark.unit

SNAPSHOT = (
    pathlib.Path(__file__).resolve().parents[2] / "schema_snapshot.graphql"
)
def _render() -> str:
    schema = WebsiteManagementEngine.build_graphql_schema()
    return print_schema(schema.graphql_schema) + "\n"


def _strip_comments(text: str) -> str:
    return "\n".join(
        line
        for line in text.splitlines()
        if not line.startswith("#")
    )


def _render() -> str:
    schema = WebsiteManagementEngine.build_graphql_schema()
    return print_schema(schema.graphql_schema) + "\n"


FROZEN_MUTATIONS = (
    "createTenant",
    "createSite",
    "putAssistantConfigVersion",
    "activateAssistantConfig",
    "createAssistantSession",
    "expireAssistantSession",
    "prepareLeadHandoff",
    "recordLeadHandoffOutcome",
    "reconcileLeadHandoff",
)

CONTRACT_ERROR_CODES = (
    "FORBIDDEN",
    "STALE_SUBJECT",
    "CONFLICT",
    "PENDING_RECONCILIATION",
)


def test_snapshot_matches_engine_schema():
    committed = _strip_comments(SNAPSHOT.read_text(encoding="utf-8"))
    fresh = _strip_comments(_render())
    if committed != fresh:
        digest_c = hashlib.sha256(committed.encode()).hexdigest()[:16]
        digest_f = hashlib.sha256(fresh.encode()).hexdigest()[:16]
        pytest.fail(
            "schema_snapshot.graphql is stale (committed "
            f"{digest_c}... vs engine {digest_f}...). Regenerate: "
            "python scripts/export_graphql_schema.py"
        )


def test_snapshot_is_stable_across_rebuilds():
    assert _render() == _render()


def test_frozen_mutation_surface_present():
    sdl = SNAPSHOT.read_text(encoding="utf-8")
    for name in FROZEN_MUTATIONS:
        assert name in sdl, f"contract mutation lost: {name}"


def test_structured_error_payload_contract_present():
    sdl = SNAPSHOT.read_text(encoding="utf-8")
    assert "ErrorCode" in sdl
    for code in CONTRACT_ERROR_CODES:
        assert code in sdl, f"structured error code lost: {code}"
    assert "error: EngineErrorType" in sdl or "EngineErrorType" in sdl


def test_no_pii_columns_on_surfaces():
    sdl = SNAPSHOT.read_text(encoding="utf-8")
    for forbidden in ("email", "phone", "transcript", "full_name", "address"):
        assert forbidden not in sdl.lower(), f"PII-like surface leaked: {forbidden}"
