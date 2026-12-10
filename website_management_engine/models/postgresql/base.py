# -*- coding: utf-8 -*-
"""PostgreSQL SQLAlchemy base metadata and shared helpers.

``Base.table_prefix`` is fixed to ``wme_`` (plan §3) and may be
overridden by ``Config.initialize`` from the ``wme_table_prefix``
setting. Models use ``declared_attr`` for ``__tablename__`` so the
prefix is applied when the class is defined.
"""
from __future__ import print_function

__author__ = "bibow"

from typing import Any, Dict, Optional
from uuid import uuid4

from sqlalchemy import ForeignKeyConstraint
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()
Base.table_prefix = "wme_"  # type: ignore[attr-defined]


def prefixed_table(name: str) -> str:
    """Return ``name`` with the configured table prefix prepended."""
    return f"{Base.table_prefix}{name}"


def prefixed_index(name: str) -> str:
    return f"{Base.table_prefix}{name}"


def tenant_fk(
    local_columns,
    remote_table: str,
    name: str,
    remote_columns=None,
    ondelete=None,
):
    """Composite tenant-scoped foreign key to a prefixed parent table.

    ``remote_columns`` defaults to the local column names; pass it when
    the child column differs from the parent one (lead handoff's
    ``marketing_connection_uuid`` references the connection's
    ``connection_uuid``)."""
    remotes = list(remote_columns or local_columns)
    assert len(remotes) == len(local_columns)
    return ForeignKeyConstraint(
        list(local_columns),
        [f"{prefixed_table(remote_table)}.{column}" for column in remotes],
        name=prefixed_index(name),
        ondelete=ondelete,
    )


def new_uuid() -> str:
    return str(uuid4())


def normalize_row(row: Any) -> Optional[Dict[str, Any]]:
    """Convert a SQLAlchemy model instance to a JSON-safe dict."""
    if row is None:
        return None
    if hasattr(row, "__table__"):
        result = {}
        for col in row.__table__.columns:
            result[col.name] = _serialize_value(getattr(row, col.name))
        return result
    return row


def _serialize_value(val: Any) -> Any:
    import datetime

    if val is None:
        return None
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val
    if isinstance(val, (list, dict)):
        return val
    return val


__all__ = [
    "Base",
    "normalize_row",
    "prefixed_table",
    "prefixed_index",
    "tenant_fk",
    "new_uuid",
]
