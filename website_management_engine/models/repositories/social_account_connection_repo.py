# -*- coding: utf-8 -*-
"""SocialAccountConnection repository (E-09, plan §7): person-only
provisioning mappings. ``link_account`` validates the credential
*reference* (never accepts secret-shaped material) and replays the same
(site, platform, account) mapping instead of duplicating it."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.social_account_connection import SocialAccountConnectionModel
from ...types.social import SocialAccountConnectionListType, SocialAccountConnectionType
from ...utils.errors import TENANT_SCOPE_INVALID, EngineError
from .analytics_connection_repo import require_credential_reference
from .pg_base import PGEntityRepository


class SocialAccountConnectionRepository(PGEntityRepository):
    model_class = SocialAccountConnectionModel
    key_attribute = "connection_uuid"
    type_class = SocialAccountConnectionType
    list_type_class = SocialAccountConnectionListType
    list_field_name = "social_account_connection_list"
    entity_name = "social_account_connection"
    LIST_FILTERS = ("site_uuid", "platform")

    def require(self, partition_key: str, connection_uuid: str) -> Any:
        row = self._get_row(partition_key, connection_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"social account connection {connection_uuid!r} does not "
                "exist in this tenant partition",
            )
        return row

    def find_mapping(
        self, partition_key: str, site_uuid: str, platform: str, account_handle: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(SocialAccountConnectionModel)
            .filter(
                SocialAccountConnectionModel.partition_key == partition_key,
                SocialAccountConnectionModel.site_uuid == site_uuid,
                SocialAccountConnectionModel.platform == platform,
                SocialAccountConnectionModel.account_handle == account_handle,
            )
            .first()
        )

    def find_by_platform_handle(
        self, partition_key: str, platform: str, account_handle: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(SocialAccountConnectionModel)
            .filter(
                SocialAccountConnectionModel.partition_key == partition_key,
                SocialAccountConnectionModel.platform == platform,
                SocialAccountConnectionModel.account_handle == account_handle,
            )
            .first()
        )

    def link_account(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        tenant_uuid: str,
        platform: str,
        account_handle: str,
        credential_ref: str,
        mapping_notes: Optional[dict],
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Insert one provisioning mapping (credential reference only);
        the same mapping replays without a second row."""
        handle = str(account_handle or "").strip()
        if not handle:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                "account_handle is required on a social account mapping",
            )
        reference = require_credential_reference(credential_ref)
        existing = self.find_mapping(partition_key, site_uuid, platform, handle)
        if existing is not None:
            return existing, False
        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        row = SocialAccountConnectionModel(
            partition_key=partition_key,
            connection_uuid=uuid4().hex,
            site_uuid=site_uuid,
            tenant_uuid=tenant_uuid,
            platform=platform,
            account_handle=handle,
            credential_ref=reference,
            mapping_notes=mapping_notes,
            status="linked",
            linked_by=principal,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row, True


__all__ = ["SocialAccountConnectionRepository", "require_credential_reference"]
