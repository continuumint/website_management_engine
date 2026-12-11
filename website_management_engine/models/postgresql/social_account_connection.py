# -*- coding: utf-8 -*-
"""SocialAccountConnection model (E-09, plan §4): one person-provisioned
account binding for a site. The credential column stores a *reference*
only (the gateway secret resolver holds the material); a linked account
is a provisioning mapping and implies no provider action (plan §9)."""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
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

SOCIAL_PLATFORMS = ("linkedin", "x", "bluesky")


class SocialAccountConnectionModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("social_account_connections")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    connection_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    tenant_uuid = Column(String(64), nullable=False)
    platform = Column(String(16), nullable=False)
    account_handle = Column(String(255), nullable=False)
    credential_ref = Column(String(255), nullable=False)
    mapping_notes = Column(JSON)
    status = Column(String(16), nullable=False, default="linked")
    linked_by = Column(String(128), nullable=False)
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
        tenant_fk(["partition_key", "site_uuid"], "sites", "fk_social_account_site"),
        # One connection per (site, platform, account) mapping: linkSocialAccount
        # replays it on retry.
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "platform",
            "account_handle",
            name=prefixed_index("uq_social_account_connection_mapping"),
        ),
        Index(
            prefixed_index("idx_social_account_platform"),
            "partition_key",
            "platform",
            "account_handle",
        ),
    )


__all__ = [
    "SocialAccountConnectionModel",
    "SOCIAL_PLATFORMS",
]
