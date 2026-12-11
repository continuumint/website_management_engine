# -*- coding: utf-8 -*-
"""WebhookReceipt model (E-06, plan §4): the append-only raw receipt of
a signed provider webhook/callback. The row stores the signature and
the verification verdict; the observation itself lives in
ProviderDeployment and no unsigned callback is ever recorded (plan §7
callback rules)."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Boolean,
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


class WebhookReceiptModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("webhook_receipts")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    receipt_uuid = Column(String(64), nullable=False, primary_key=True)
    deploy_run_uuid = Column(String(64), nullable=False)
    source = Column(String(64), nullable=False, default="provider_callback")
    payload_hash = Column(String(64), nullable=False)
    signature = Column(String(255), nullable=False)
    verified = Column(Boolean, nullable=False, default=False)
    payload = Column(JSON, nullable=False, default=dict)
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
            "fk_webhook_receipt_run",
        ),
        Index(
            prefixed_index("idx_webhook_receipt_run"),
            "partition_key",
            "deploy_run_uuid",
        ),
    )


__all__ = ["WebhookReceiptModel"]
