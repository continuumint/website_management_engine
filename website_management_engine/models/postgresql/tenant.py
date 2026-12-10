# -*- coding: utf-8 -*-
"""Tenant model: the gateway identity mapping only (S2-1).

Created after the control plane provisions the Part-Id; one tenant per
gateway partition. Stores the HMAC secret *reference* (never key
material) used to fingerprint confirmed lead payloads.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import BigInteger, Column, Index, String, TIMESTAMP, UniqueConstraint, text, func
from sqlalchemy.orm import declared_attr

from .base import Base, prefixed_index, prefixed_table


class TenantModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("tenants")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    tenant_uuid = Column(String(64), nullable=False, primary_key=True)
    tenant_name = Column(String(255), nullable=False)
    gateway_endpoint_id = Column(String(64), nullable=False)
    gateway_part_id = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="active")
    hmac_secret_ref = Column(String(255), nullable=False)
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
        UniqueConstraint("partition_key", name=prefixed_index("uq_tenant_partition")),
        Index(
            prefixed_index("idx_tenant_gateway_identity"),
            "partition_key",
            "gateway_endpoint_id",
            "gateway_part_id",
        ),
    )


__all__ = ["TenantModel"]
