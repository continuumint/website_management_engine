# -*- coding: utf-8 -*-
"""ProviderDeployment model (E-06, plan §4/§7): one appended provider
observation for a fenced deploy run, HMAC-verified against the tenant
secret reference at the mutation guard. Append-only: no update path
exists and the observation hash replays deterministically (same
observation content returns the original row)."""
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
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk


class ProviderDeploymentModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("provider_deployments")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    provider_uuid = Column(String(64), nullable=False, primary_key=True)
    deploy_run_uuid = Column(String(64), nullable=False)
    observation_hash = Column(String(64), nullable=False)
    observation = Column(JSON, nullable=False)
    signature = Column(String(255), nullable=False)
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
            ["partition_key", "deploy_run_uuid"],
            "deploy_runs",
            "fk_provider_deployment_run",
        ),
        UniqueConstraint(
            "partition_key",
            "observation_hash",
            name=prefixed_index("uq_provider_deployment_observation"),
        ),
        Index(
            prefixed_index("idx_provider_deployment_run"),
            "partition_key",
            "deploy_run_uuid",
        ),
    )


__all__ = ["ProviderDeploymentModel"]
