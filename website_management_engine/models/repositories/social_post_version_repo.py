# -*- coding: utf-8 -*-
"""SocialPostVersion repository (E-09, plan §7): immutable frozen copies
of social post drafts. ``freeze_version`` dedupes on the exact draft
content hash (an identical freeze replays) and — on first freeze —
submits the pending human review request (subject_type
social_post_version) that recordContentDecision later binds to the
exact post hash and destination."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.social_post_version import SocialPostVersionModel
from ...types.social import SocialPostVersionListType, SocialPostVersionType
from ...utils.crypto import content_hash
from ...utils.errors import TENANT_SCOPE_INVALID, EngineError
from .decision_request_repo import DecisionRequestPGRepository
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository


def social_post_hash(
    platform: str, body: str, media_refs: list, link_metadata: Optional[dict]
) -> str:
    """The platform-bound post content hash (body + media + link
    metadata). A later draft edit freezes to a different hash, so prior
    authorization (decisions bind the hash) is implicitly void."""
    return content_hash(
        {
            "platform": platform,
            "body": body,
            "media_refs": list(media_refs or []),
            "link_metadata": link_metadata,
        }
    )


class SocialPostVersionRepository(PGEntityRepository):
    model_class = SocialPostVersionModel
    key_attribute = "version_uuid"
    type_class = SocialPostVersionType
    list_type_class = SocialPostVersionListType
    list_field_name = "social_post_version_list"
    entity_name = "social_post_version"
    LIST_FILTERS = ("draft_uuid", "site_uuid")

    def require(self, partition_key: str, version_uuid: str) -> Any:
        row = self._get_row(partition_key, version_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"social post version {version_uuid!r} does not exist in "
                "this tenant partition",
            )
        return row

    def get_by_hash(
        self, partition_key: str, draft_uuid: str, post_hash: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(SocialPostVersionModel)
            .filter(
                SocialPostVersionModel.partition_key == partition_key,
                SocialPostVersionModel.draft_uuid == draft_uuid,
                SocialPostVersionModel.post_hash == post_hash,
            )
            .first()
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def freeze_version(
        self,
        session: Session,
        *,
        partition_key: str,
        draft: Any,
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Freeze one immutable version; same (draft, content hash)
        replays. The first freeze commits the pending review request
        and the outbox event in one transaction."""
        post_hash = social_post_hash(
            draft.platform, draft.body, draft.media_refs, draft.link_metadata
        )
        existing = self.get_by_hash(partition_key, draft.draft_uuid, post_hash)
        if existing is not None:
            return existing, False

        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        version_uuid = uuid4().hex
        row = SocialPostVersionModel(
            partition_key=partition_key,
            version_uuid=version_uuid,
            draft_uuid=draft.draft_uuid,
            site_uuid=draft.site_uuid,
            tenant_uuid=draft.tenant_uuid,
            platform=draft.platform,
            body=draft.body,
            media_refs=list(draft.media_refs or []),
            link_metadata=draft.link_metadata,
            post_hash=post_hash,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        session.flush()
        DecisionRequestPGRepository().submit_request(
            session,
            partition_key=partition_key,
            site_uuid=draft.site_uuid,
            subject_type="social_post_version",
            subject_uuid=version_uuid,
            subject_hash=post_hash,
            request_type="social_post_review",
            actor=actor,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=draft.site_uuid,
            operation="social_post_version.frozen",
            subject_type="social_post_version",
            subject_uuid=version_uuid,
            payload={
                "draft_uuid": draft.draft_uuid,
                "post_hash": post_hash,
                "platform": draft.platform,
                "frozen_by": principal,
            },
            actor=actor,
        )
        session.commit()
        return row, True


__all__ = ["SocialPostVersionRepository", "social_post_hash"]
