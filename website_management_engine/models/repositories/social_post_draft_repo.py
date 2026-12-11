# -*- coding: utf-8 -*-
"""SocialPostDraft repository (E-09, plan §7): editable platform-scoped
post drafts created by agents or persons. The mutation layer owns the
platform constraint and site-existence guards."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.social_post_draft import SocialPostDraftModel
from ...types.social import SocialPostDraftListType, SocialPostDraftType
from ...utils.errors import TENANT_SCOPE_INVALID, EngineError
from .pg_base import PGEntityRepository


class SocialPostDraftRepository(PGEntityRepository):
    model_class = SocialPostDraftModel
    key_attribute = "draft_uuid"
    type_class = SocialPostDraftType
    list_type_class = SocialPostDraftListType
    list_field_name = "social_post_draft_list"
    entity_name = "social_post_draft"
    LIST_FILTERS = ("site_uuid", "platform")

    def require(self, partition_key: str, draft_uuid: str) -> Any:
        row = self._get_row(partition_key, draft_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"social post draft {draft_uuid!r} does not exist in "
                "this tenant partition",
            )
        return row

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def create_draft(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        tenant_uuid: str,
        platform: str,
        body: str,
        media_refs: list,
        link_metadata: Optional[dict],
        actor: dict,
    ) -> Any:
        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        draft_uuid = uuid4().hex
        row = SocialPostDraftModel(
            partition_key=partition_key,
            draft_uuid=draft_uuid,
            site_uuid=site_uuid,
            tenant_uuid=tenant_uuid,
            platform=platform,
            body=body,
            media_refs=list(media_refs or []),
            link_metadata=link_metadata,
            status="draft",
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return row


__all__ = ["SocialPostDraftRepository"]
