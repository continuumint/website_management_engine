# -*- coding: utf-8 -*-
"""DomainAssignment model (E-08, phase 7): an authorized mapping, never
a production action.

Assigning a domain to a site records who maps what, under which
provider, with its duplicate window. It never provisiones, verifies or
configures a provider (plan §4 provisioning: no implicit production
creation). One assignment per (site, domain, provider): the identical
assignment replays.
"""
from __future__ import print_function

__author__ = "bibow"

from sqlalchemy import (
    BigInteger,
    Column,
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


class DomainAssignmentModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("domain_assignments")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    assignment_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    domain = Column(String(255), nullable=False)
    provider = Column(String(64), nullable=False)
    mapping_notes = Column(JSON)
    duplicate_window_hours = Column(Integer)
    status = Column(String(32), nullable=False, default="assigned")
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
            "fk_domain_assignment_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "domain",
            "provider",
            name=prefixed_index("uq_domain_assignment_mapping"),
        ),
        Index(
            prefixed_index("idx_domain_assignment_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["DomainAssignmentModel"]
