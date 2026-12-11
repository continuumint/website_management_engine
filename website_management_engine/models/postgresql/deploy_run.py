# -*- coding: utf-8 -*-
"""DeployRun model (E-06, plan §4/§7): one fenced deploy claim against
a frozen release manifest. The claim holds a fence token (stored as
its SHA-256) and a single-writer lease; stale fenced attempts are
rejected at the mutation guard. ``pending_reconciliation`` is the
plan §7 state: a lease expiry or an outcome=unknown completion never
proves the write failed, so the run waits for human reconciliation
instead of being marked failed."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    TIMESTAMP,
    UniqueConstraint,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

DEPLOY_RUN_STATUSES = (
    "running",
    "completed",
    "failed",
    "pending_reconciliation",
)
DEPLOY_RUN_OUTCOMES = ("completed", "failed", "unknown")


class DeployRunModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("deploy_runs")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    deploy_run_uuid = Column(String(64), nullable=False, primary_key=True)
    manifest_uuid = Column(String(64), nullable=False)
    site_uuid = Column(String(64), nullable=False)
    target_uuid = Column(String(64), nullable=False)
    manifest_hash = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="running")
    outcome = Column(String(16))
    evidence = Column(JSON)
    fence_token_hash = Column(String(64), nullable=False)
    lease_seconds = Column(Integer, nullable=False, default=600)
    lease_expires_at = Column(DateTime(timezone=True), nullable=False)
    started_by = Column(String(128), nullable=False)
    started_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    completed_at = Column(TIMESTAMP(timezone=True))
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
            ["partition_key", "manifest_uuid"],
            "release_manifests",
            "fk_deploy_run_manifest",
        ),
        # One fenced claim per manifest: beginDeployRun replays it.
        UniqueConstraint(
            "partition_key",
            "manifest_uuid",
            name=prefixed_index("uq_deploy_run_manifest"),
        ),
        Index(
            prefixed_index("idx_deploy_run_status"),
            "partition_key",
            "status",
        ),
    )


__all__ = ["DeployRunModel", "DEPLOY_RUN_STATUSES", "DEPLOY_RUN_OUTCOMES"]
