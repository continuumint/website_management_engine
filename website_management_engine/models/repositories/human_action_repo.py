# -*- coding: utf-8 -*-
"""HumanAction repository (E-05 human review): append-only audit of
human-authoritative actions. ``append_action`` inserts inside the
caller's transaction; rows are never updated or deleted."""
from __future__ import print_function

import datetime
from typing import Optional
from uuid import uuid4

from ..postgresql.human_action import HumanActionModel
from ...types.decision_request import HumanActionListType, HumanActionType
from .pg_base import PGEntityRepository


class HumanActionPGRepository(PGEntityRepository):
    model_class = HumanActionModel
    key_attribute = "action_uuid"
    type_class = HumanActionType
    list_type_class = HumanActionListType
    list_field_name = "human_action_list"
    entity_name = "human_action"
    LIST_FILTERS = ("site_uuid", "action_type", "subject_type", "subject_uuid")
    order_column = "created_at"

    def insert_update(self, info, **kwargs):
        raise ValueError(
            "HumanAction rows are append-only audit records; they are "
            "written once when the action is performed."
        )

    def delete(self, info, **kwargs) -> bool:
        return False

    def append_action(
        self,
        session,
        *,
        partition_key: str,
        site_uuid: str,
        action_type: str,
        subject_type: str,
        subject_uuid: str,
        subject_hash: Optional[str],
        actor: dict,
        details: Optional[dict] = None,
    ):
        now = datetime.datetime.now(datetime.timezone.utc)
        row = HumanActionModel(
            partition_key=partition_key,
            action_uuid=uuid4().hex,
            site_uuid=site_uuid,
            action_type=action_type,
            subject_type=subject_type,
            subject_uuid=subject_uuid,
            subject_hash=subject_hash,
            actor_principal=actor["principal"],
            actor_kind=actor.get("kind", "person"),
            details=dict(details or {}),
            revision=0,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row


__all__ = ["HumanActionPGRepository"]
