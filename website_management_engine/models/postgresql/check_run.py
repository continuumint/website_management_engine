# -*- coding: utf-8 -*-
"""CheckRun model (E-06, plan §4): one integrity/verification run
attached to a frozen manifest. Freezing appends the manifest-integrity
check (item-hash completeness) that passed in the same transaction as
the freeze."""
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

CHECK_RUN_STATUSES = ("passed", "failed")


class CheckRunModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("check_runs")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    check_uuid = Column(String(64), nullable=False, primary_key=True)
    manifest_uuid = Column(String(64), nullable=False)
    site_uuid = Column(String(64), nullable=False)
    check_type = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False)
    result = Column(JSON, nullable=False, default=dict)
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
            "fk_check_run_manifest",
        ),
        Index(
            prefixed_index("idx_check_run_manifest"),
            "partition_key",
            "manifest_uuid",
        ),
    )


__all__ = ["CheckRunModel"]
