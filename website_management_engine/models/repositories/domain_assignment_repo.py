# -*- coding: utf-8 -*-
"""DomainAssignment repository (E-08, phase 7): the authorized domain
mapping. ``assign_domain`` replays the identical
(site, domain, provider) assignment instead of duplicating it and
never provisions or configures a provider."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.domain_assignment import DomainAssignmentModel
from ...types.insight import (
    DomainAssignmentListType,
    DomainAssignmentType,
)
from ...utils.errors import CONFLICT, EngineError
from .pg_base import PGEntityRepository


class DomainAssignmentPGRepository(PGEntityRepository):
    model_class = DomainAssignmentModel
    key_attribute = "assignment_uuid"
    type_class = DomainAssignmentType
    list_type_class = DomainAssignmentListType
    list_field_name = "domain_assignment_list"
    entity_name = "domain_assignment"
    LIST_FILTERS = ("site_uuid", "status")

    def find_by_mapping(
        self, partition_key: str, site_uuid: str, domain: str,
        provider: str,
    ) -> Optional[Any]:
        return (
            self._session()
            .query(DomainAssignmentModel)
            .filter(
                DomainAssignmentModel.partition_key == partition_key,
                DomainAssignmentModel.site_uuid == site_uuid,
                DomainAssignmentModel.domain == domain,
                DomainAssignmentModel.provider == provider,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def assign_domain(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        domain: str,
        provider: str,
        mapping_notes: Optional[dict],
        duplicate_window_hours: Optional[int],
        actor: dict,
    ) -> Tuple[Any, bool]:
        domain = str(domain).strip()
        provider = str(provider).strip()
        if not domain or not provider:
            raise EngineError(
                CONFLICT,
                "domain and provider must be non-empty",
            )
        existing = self.find_by_mapping(
            partition_key, site_uuid, domain, provider
        )
        if existing is not None:
            return existing, False

        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        row = DomainAssignmentModel(
            partition_key=partition_key,
            assignment_uuid=uuid4().hex,
            site_uuid=site_uuid,
            domain=domain,
            provider=provider,
            mapping_notes=mapping_notes,
            duplicate_window_hours=(
                int(duplicate_window_hours)
                if duplicate_window_hours is not None
                else 24
            ),
            status="assigned",
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["DomainAssignmentPGRepository"]
