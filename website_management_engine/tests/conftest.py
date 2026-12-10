# -*- coding: utf-8 -*-
"""Shared fixtures.

IMPORTANT LIMIT: the SQLite fixture backs pure-logic guard/state/
persistence tests only. SQLite has no row-level security, so **RLS,
tenant isolation, and policy installation cannot be certified here**
(plan §9: SQLite or mock tests cannot certify RLS); those require the
pytest-postgresql fixture under a constrained runtime role, which is
an owner-provisioned environment (S1-1 acceptance gates, unresolved).
"""
from __future__ import print_function

import pathlib
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from website_management_engine.handlers.config import Config  # noqa: E402
from website_management_engine.models.postgresql.base import (  # noqa: E402
    Base,
)
import website_management_engine.models.postgresql  # noqa: E402,F401


@pytest.fixture
def db_session(monkeypatch):
    """In-memory SQLite session behind the engine's repository boundary.

    Registers the ten phase 0-1 tables; no RLS policies exist here and
    none can — see module docstring.
    """
    Base.table_prefix = "wme_"
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    import website_management_engine.models.postgresql as models

    Base.metadata.create_all(engine)
    from sqlalchemy.orm import sessionmaker

    bound = sessionmaker(bind=engine, expire_on_commit=False)()
    monkeypatch.setattr(Config, "db_session", bound, raising=False)
    monkeypatch.setattr(
        Config, "SECRET_RESOLVER", lambda ref: b"test-tenant-hmac-key"
    )
    yield bound
    Base.metadata.drop_all(engine)
    bound.close()
    engine.dispose()


def principal_context(
    partition_key: str = "ep1#part1",
    user_id: str = "op#1",
    roles=("operator",),
    **extra,
):
    context = {"partition_key": partition_key, "user_id": user_id, "roles": list(roles)}
    context.update(extra)
    return context


def fake_info(context):
    return SimpleNamespace(context=context)


@pytest.fixture
def operator_info():
    return fake_info(principal_context())


@pytest.fixture
def agent_info():
    return fake_info(
        principal_context(user_id="agent:runtime-1", roles=("agent",))
    )


@pytest.fixture
def approver_info():
    return fake_info(principal_context(user_id="ap#1", roles=("approver",)))


@pytest.fixture
def editor_info():
    return fake_info(principal_context(user_id="ed#1", roles=("editor",)))
