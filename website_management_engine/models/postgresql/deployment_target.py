# -*- coding: utf-8 -*-
"""DeploymentTarget model (E-06, plan §4/§5): the authorized
account/target mapping a release manifest binds. A manifest may freeze
only against a target recorded as ``authorized`` for its site; the
deploy claim re-checks the binding at run start."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    Index,
    String,
    TIMESTAMP,
    func,
)
from sqlalchemy.ext.declarative import declared_attr

from .base import Base, prefixed_index, prefixed_table, tenant_fk

DEPLOYMENT_TARGET_STATUSES = ("authorized", "revoked")


class DeploymentTargetModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("deployment_targets")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    target_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    provider = Column(String(32), nullable=False)
    account_ref = Column(String(255), nullable=False)
    status = Column(String(16), nullable=False, default="authorized")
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
            "fk_deployment_target_site",
        ),
        Index(
            prefixed_index("idx_deployment_target_status"),
            "partition_key",
            "site_uuid",
            "status",
        ),
    )


__all__ = ["DeploymentTargetModel"]
