# -*- coding: utf-8 -*-
"""StateTransition repository (S2-3): append-only audit rows.

``append_transition`` inserts without committing so every mutating
repository can write the domain change and its audit row in one
transaction. Transitions are never updated or deleted.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from uuid import uuid4
from typing import Any, Optional

from sqlalchemy.orm import Session

from ..postgresql.state_transition import StateTransitionModel
from ...types.state_transition import StateTransitionListType, StateTransitionType
from .pg_base import PGEntityRepository


class StateTransitionPGRepository(PGEntityRepository):
    model_class = StateTransitionModel
    key_attribute = "transition_uuid"
    type_class = StateTransitionType
    list_type_class = StateTransitionListType
    list_field_name = "state_transition_list"
    entity_name = "state_transition"
    LIST_FILTERS = ("entity_type", "entity_uuid", "to_state", "trigger")
    order_column = "created_at"

    def append_transition(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: Optional[str],
        entity_type: str,
        entity_uuid: str,
        from_state: Optional[str],
        to_state: str,
        trigger: str,
        actor: dict,
        correlation_id: Optional[str],
    ) -> Any:
        now = datetime.datetime.now(datetime.timezone.utc)
        row = StateTransitionModel(
            partition_key=partition_key,
            transition_uuid=uuid4().hex,
            site_uuid=site_uuid,
            entity_type=entity_type,
            entity_uuid=entity_uuid,
            from_state=from_state,
            to_state=to_state,
            trigger=trigger,
            actor_kind=actor.get("kind", "person"),
            actor_principal=actor["principal"],
            correlation_id=correlation_id,
            created_by=actor["principal"],
            created_at=now,
            updated_by=actor["principal"],
            updated_at=now,
        )
        session.add(row)
        return row


__all__ = ["StateTransitionPGRepository"]
