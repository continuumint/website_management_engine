# -*- coding: utf-8 -*-
"""AssistantConfigVersion model: immutable approved runtime configuration
(S2-1, architecture §3.1).

Status flow: ``draft`` -> ``active`` (via approver activation) ->
``retired``. Content columns are frozen once the row leaves ``draft``;
only status/audit columns may change.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    func,func, 
    JSON,
    BigInteger,
    Column,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    TIMESTAMP,
    UniqueConstraint,
    text,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

CONFIG_VERSION_STATUSES = ("draft", "active", "retired")


class AssistantConfigVersionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("assistant_config_versions")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    config_version_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    version_no = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default="draft")
    # Approved knowledge scope, allowed lead fields (field *names* only —
    # never values), allowed tools.
    knowledge_scope = Column(JSON, nullable=False, default=dict)
    allowed_lead_fields = Column(JSON, nullable=False, default=list)
    allowed_tools = Column(JSON, nullable=False, default=list)
    # Per-locale AI disclosure and consent text versions.
    disclosure = Column(JSON, nullable=False, default=dict)
    consent_policy_version = Column(String(64), nullable=False)
    model_provider = Column(String(64), nullable=False)
    model_name = Column(String(128), nullable=False)
    model_terms_version = Column(String(64), nullable=False)
    # Session expiry policy, e.g. {"session_ttl_seconds": 3600}.
    session_expiry_policy = Column(JSON, nullable=False, default=dict)
    approved_at = Column(TIMESTAMP(timezone=True))
    approved_by = Column(String(128))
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
            "fk_config_version_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "version_no",
            name=prefixed_index("uq_config_version_no"),
        ),
        Index(
            prefixed_index("idx_config_version_site_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["AssistantConfigVersionModel", "CONFIG_VERSION_STATUSES"]
