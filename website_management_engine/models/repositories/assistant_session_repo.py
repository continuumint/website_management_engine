# -*- coding: utf-8 -*-
"""AssistantSession repository (S2-2).

Sessions are looked up by token hash (never the token), pin the site's
active AssistantConfigVersion, and carry their owning gateway
principal for the resume/submit ownership checks.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any, Optional, Tuple

from sqlalchemy.orm import Session

from ..postgresql.assistant_session import AssistantSessionModel
from ...types.assistant_session import AssistantSessionListType, AssistantSessionType
from ...utils.errors import CONFLICT, EngineError
from ...utils.lifecycle import SESSION_ALLOWED, assert_transition
from .pg_base import PGEntityRepository


class AssistantSessionPGRepository(PGEntityRepository):
    model_class = AssistantSessionModel
    key_attribute = "session_uuid"
    type_class = AssistantSessionType
    list_type_class = AssistantSessionListType
    list_field_name = "assistant_session_list"
    entity_name = "assistant_session"
    LIST_FILTERS = ("site_uuid", "status", "config_version_uuid")

    def get_by_token_hash(self, partition_key: str, token_hash: str) -> Optional[Any]:
        return (
            self._session()
            .query(AssistantSessionModel)
            .filter(
                AssistantSessionModel.partition_key == partition_key,
                AssistantSessionModel.token_hash == token_hash,
            )
            .first()
        )

    def create_session(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        config_version_uuid: str,
        token_hash: str,
        owner_principal: str,
        expires_at: datetime.datetime,
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Insert one active session atomically.

        Token hashes are unique per partition: an exact token replay
        returns the existing row (``created=False``); the caller keeps
        the response identical, so the write is idempotent.
        """
        from .state_transition_repo import StateTransitionPGRepository

        existing = self.get_by_token_hash(partition_key, token_hash)
        if existing is not None:
            return existing, False
        session_uuid = uuid4().hex
        now = datetime.datetime.now(datetime.timezone.utc)
        row = AssistantSessionModel(
            partition_key=partition_key,
            session_uuid=session_uuid,
            site_uuid=site_uuid,
            config_version_uuid=config_version_uuid,
            token_hash=token_hash,
            owner_principal=owner_principal,
            status="active",
            expires_at=expires_at,
            bounded_task_refs={},
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            entity_type="assistant_session",
            entity_uuid=session_uuid,
            from_state=None,
            to_state="active",
            trigger="createAssistantSession",
            actor=actor,
            correlation_id=session_uuid,
        )
        return row, True

    def expire_session(
        self,
        session: Session,
        *,
        partition_key: str,
        session_uuid: str,
        actor: dict,
        expected_revision: Optional[int] = None,
        trigger: Optional[str] = None,
    ) -> Tuple[Any, bool]:
        """Expire one session; idempotent (expired -> expired replay)."""
        from .state_transition_repo import StateTransitionPGRepository

        row = self._get_row(partition_key, session_uuid)
        if row is None:
            raise EngineError(
                CONFLICT, f"no session {session_uuid!r} in this tenant"
            )
        if row.status == "expired":
            return row, False

        if expected_revision is not None and int(expected_revision) != int(
            row.revision or 0
        ):
            raise EngineError(
                CONFLICT,
                f"session {session_uuid!r} changed since it was read "
                f"(expected revision {expected_revision}, found "
                f"{row.revision})",
                {"session_uuid": session_uuid},
            )
        assert_transition(
            SESSION_ALLOWED, row.status, "expired", "assistant session"
        )
        row.status = "expired"
        row.expired_at = datetime.datetime.now(datetime.timezone.utc)
        row.revision = int(row.revision or 0) + 1
        row.updated_by = actor["principal"]
        row.updated_at = datetime.datetime.now(datetime.timezone.utc)
        StateTransitionPGRepository().append_transition(
            session,
            partition_key=partition_key,
            site_uuid=row.site_uuid,
            entity_type="assistant_session",
            entity_uuid=session_uuid,
            from_state="active",
            to_state="expired",
            trigger=trigger or "expireAssistantSession",
            actor=actor,
            correlation_id=session_uuid,
        )
        session.commit()
        return row, True



    def list_due(
        self,
        *,
        now,
        limit: Optional[int] = None,
    ):
        """Active sessions whose ``expires_at`` is past ``now``
        (session-expiry job input; runs inside the session's RLS
        scope)."""
        query = (
            self._session()
            .query(AssistantSessionModel)
            .filter(
                AssistantSessionModel.status == "active",
                AssistantSessionModel.expires_at < now,
            )
            .order_by(AssistantSessionModel.expires_at.asc())
        )
        if limit is not None:
            query = query.limit(int(limit))
        return query.all()

    def count_expired_before(
        self,
        *,
        partition_key: str,
        site_uuid: str,
        now,
    ) -> int:
        """Sessions with expiry in the past, in valid states
        (siteReadiness aggregate)."""
        return (
            self._session()
            .query(AssistantSessionModel)
            .filter(
                AssistantSessionModel.partition_key == partition_key,
                AssistantSessionModel.site_uuid == site_uuid,
                AssistantSessionModel.expires_at < now,
                AssistantSessionModel.status.in_(("active", "expired")),
            )
            .count()
        )
__all__ = ["AssistantSessionPGRepository"]
