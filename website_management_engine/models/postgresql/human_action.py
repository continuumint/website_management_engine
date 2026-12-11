# -*- coding: utf-8 -*-
"""HumanAction model (E-05 human review, plan §5/§7): the append-only
audit of every human-authoritative engine action, with the actor
derived by the gateway (never accepted from the caller) and the exact
subject binding the action covered."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    TIMESTAMP,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class HumanActionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("human_actions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    action_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    action_type = Column(String(64), nullable=False)
    subject_type = Column(String(32), nullable=False)
    subject_uuid = Column(String(64), nullable=False)
    subject_hash = Column(String(64))
    actor_principal = Column(String(128), nullable=False)
    actor_kind = Column(String(16), nullable=False, default="person")
    details = Column(JSON, nullable=False, default=dict)
    revision = Column(BigInteger, nullable=False, default=0)
    created_by = Column(String(128), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_by = Column(String(128), nullable=False)
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        server_onupdate=func.now(),
    )

    __table_args__ = (
        tenant_fk(
            ["partition_key", "site_uuid"],
            "sites",
            "fk_human_action_site",
        ),
        Index(
            prefixed_index("idx_human_action_subject"),
            "partition_key",
            "subject_type",
            "subject_uuid",
        ),
    )


__all__ = ["HumanActionModel"]
