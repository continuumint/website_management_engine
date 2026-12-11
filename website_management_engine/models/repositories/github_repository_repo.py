# -*- coding: utf-8 -*-
"""GithubRepository repository (E-08, phase 7): the authorized
repository mapping. ``link_repository`` replays the identical
(site, owner, name) mapping instead of duplicating it and never
performs any provider action."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.github_repository import GithubRepositoryModel
from ...types.insight import (
    GithubRepositoryListType,
    GithubRepositoryType,
)
from ...utils.errors import CONFLICT, EngineError
from .pg_base import PGEntityRepository


class GithubRepositoryPGRepository(PGEntityRepository):
    model_class = GithubRepositoryModel
    key_attribute = "repository_uuid"
    type_class = GithubRepositoryType
    list_type_class = GithubRepositoryListType
    list_field_name = "github_repository_list"
    entity_name = "github_repository"
    LIST_FILTERS = ("site_uuid", "status")

    def find_by_mapping(
        self, partition_key: str, site_uuid: str, repo_owner: str,
        repo_name: str,
    ) -> Optional[Any]:
        return (
            self._session()
            .query(GithubRepositoryModel)
            .filter(
                GithubRepositoryModel.partition_key == partition_key,
                GithubRepositoryModel.site_uuid == site_uuid,
                GithubRepositoryModel.repo_owner == repo_owner,
                GithubRepositoryModel.repo_name == repo_name,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def link_repository(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        repo_owner: str,
        repo_name: str,
        mapping_notes: Optional[dict],
        duplicate_window_hours: Optional[int],
        actor: dict,
    ) -> Tuple[Any, bool]:
        repo_owner = str(repo_owner).strip()
        repo_name = str(repo_name).strip()
        if not repo_owner or not repo_name:
            raise EngineError(
                CONFLICT,
                "repo_owner and repo_name must be non-empty",
            )
        existing = self.find_by_mapping(
            partition_key, site_uuid, repo_owner, repo_name
        )
        if existing is not None:
            return existing, False

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = GithubRepositoryModel(
            partition_key=partition_key,
            repository_uuid=uuid4().hex,
            site_uuid=site_uuid,
            repo_owner=repo_owner,
            repo_name=repo_name,
            mapping_notes=mapping_notes,
            duplicate_window_hours=(
                int(duplicate_window_hours)
                if duplicate_window_hours is not None
                else 24
            ),
            status="linked",
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["GithubRepositoryPGRepository"]
