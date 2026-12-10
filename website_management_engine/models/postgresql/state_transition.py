# -*- coding: utf-8 -*-
"""StateTransition model: append-only lifecycle audit log (S2-3).

Audit/evidence tables reference their subject by correlation columns
(``entity_type``/``entity_uuid``) rather than a composite foreign key:
the subject may be a ``tenant`` row that predates any site, and each
subject table has its own shape. Domain *children* (site,
config version, connection, session, handoff) carry enforced
composite tenant-scoped foreign keys instead.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import Column, Index, String, TIMESTAMP, text, func
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table


class StateTransitionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("state_transitions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    transition_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64))
    entity_type = Column(String(64), nullable=False)
    entity_uuid = Column(String(64), nullable=False)
    from_state = Column(String(64))
    to_state = Column(String(64), nullable=False)
    trigger = Column(String(64), nullable=False)
    actor_kind = Column(String(16), nullable=False)
    actor_principal = Column(String(128), nullable=False)
    correlation_id = Column(String(64))
    created_by = Column(String(128), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_by = Column(String(128), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        server_onupdate=func.now(),
    )

    @declared_attr
    def __table_args__(cls):
        return (
            Index(
                prefixed_index("idx_state_transition_subject"),
                "partition_key",
                "entity_type",
                "entity_uuid",
            ),
            Index(
                prefixed_index("idx_state_transition_site"),
                "partition_key",
                "site_uuid",
            ),
        )


__all__ = ["StateTransitionModel"]
