# -*- coding: utf-8 -*-
"""GithubRepository model (E-08, phase 7): an authorized mapping, never
a production action.

Creating a record links an owner/name repository to a site the same
way AnalyticsConnection maps an analytics property: it authorizes a
mapping, and it never creates, writes to or deploys anything on the
provider (plan §4 provisioning: no implicit production creation). One
mapping per (site, owner, name): the identical mapping replays.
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


class GithubRepositoryModel(Base):
    @declared_attr
    def __tablename__(cls) -> str:
        return prefixed_table("github_repositories")

    partition_key = Column(String(128), nullable=False, primary_key=True)
    repository_uuid = Column(String(64), nullable=False, primary_key=True)
    site_uuid = Column(String(64), nullable=False)
    repo_owner = Column(String(255), nullable=False)
    repo_name = Column(String(255), nullable=False)
    mapping_notes = Column(JSON)
    duplicate_window_hours = Column(Integer)
    status = Column(String(32), nullable=False, default="linked")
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
            "fk_github_repository_site",
        ),
        UniqueConstraint(
            "partition_key",
            "site_uuid",
            "repo_owner",
            "repo_name",
            name=prefixed_index("uq_github_repository_mapping"),
        ),
        Index(
            prefixed_index("idx_github_repository_site"),
            "partition_key",
            "site_uuid",
        ),
    )


__all__ = ["GithubRepositoryModel"]
