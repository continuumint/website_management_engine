# -*- coding: utf-8 -*-
"""AssistantSession model: bound, expiring conversation lease (S2-2).

Only the token *hash* is stored, never the opaque token. Each session
pins its site and the AssistantConfigVersion active at creation.
Ownership (``owner_principal``) is enforced on resume and on submit.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    JSON,
    BigInteger,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class AssistantSessionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("assistant_sessions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    session_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    config_version_uuid = Column(String(64), nullable=False)
    token_hash = Column(String(128), nullable=False)
    owner_principal = Column(String(128), nullable=False)
    status = Column(String(16), nullable=False, default="active")
    expires_at = Column(DateTime(timezone=True), nullable=False)
    expired_at = Column(DateTime(timezone=True))
    bounded_task_refs = Column(JSON, nullable=False, default=dict)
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
            "fk_session_site",
        ),
        tenant_fk(
            ["partition_key", "config_version_uuid"],
            "assistant_config_versions",
            "fk_session_config_version",
        ),
        UniqueConstraint(
            "partition_key",
            "token_hash",
            name=prefixed_index("uq_session_token_hash"),
        ),
        Index(
            prefixed_index("idx_session_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
        Index(
            prefixed_index("idx_session_expires_at"),
            "partition_key",
            "expires_at",
        ),
    )


__all__ = ["AssistantSessionModel"]
