# -*- coding: utf-8 -*-
"""ApprovalDecision repository (E-05 human review): read projection for
recorded decisions; rows are written only by the guarded
``decision_request_repo.record_decision`` path."""
from __future__ import print_function

from ..postgresql.approval_decision import ApprovalDecisionModel
from ...types.decision_request import (
    ApprovalDecisionListType,
    ApprovalDecisionType,
)
from .pg_base import PGEntityRepository


class ApprovalDecisionPGRepository(PGEntityRepository):
    model_class = ApprovalDecisionModel
    key_attribute = "decision_uuid"
    type_class = ApprovalDecisionType
    list_type_class = ApprovalDecisionListType
    list_field_name = "approval_decision_list"
    entity_name = "approval_decision"
    LIST_FILTERS = ("site_uuid", "request_uuid", "action", "subject_uuid", "decided_by")

    def insert_update(self, info, **kwargs):
        raise ValueError(
            "ApprovalDecision rows are written only through "
            "putContentDraft-style guarded mutation "
            "recordContentDecision, never by direct repository writes."
        )

    def delete(self, info, **kwargs) -> bool:
        return False


__all__ = ["ApprovalDecisionPGRepository"]
