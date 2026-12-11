# -*- coding: utf-8 -*-
"""EnhancementProposal repository (E-08, phase 7): draft proposals
over insights, accepted only by a person through the content draft
path.

``create_proposal`` binds the exact insight and baseline version
(existence required; foreign partition -> TENANT_SCOPE_INVALID) and
always leaves ``status`` at ``proposed``. ``accept`` transitions the
row and increments its revision; the draft itself is written by the
content document repository (putContentDraft semantics) so no version
and no release authorization is ever created here.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.content_insight import ContentInsightModel
from ..postgresql.content_version import ContentVersionModel
from ..postgresql.enhancement_proposal import EnhancementProposalModel
from ...types.insight import (
    EnhancementProposalListType,
    EnhancementProposalType,
)
from ...utils.errors import STALE_SUBJECT, TENANT_SCOPE_INVALID, EngineError
from .pg_base import PGEntityRepository


class EnhancementProposalPGRepository(PGEntityRepository):
    model_class = EnhancementProposalModel
    key_attribute = "proposal_uuid"
    type_class = EnhancementProposalType
    list_type_class = EnhancementProposalListType
    list_field_name = "enhancement_proposal_list"
    entity_name = "enhancement_proposal"
    LIST_FILTERS = ("site_uuid", "status")

    def require(
        self, partition_key: str, proposal_uuid: str
    ) -> Any:
        row = self._get_row(partition_key, proposal_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"enhancement proposal {proposal_uuid!r} does not exist "
                "in this tenant partition",
            )
        return row

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def create_proposal(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        insight_uuid: str,
        baseline_content_version_uuid: str,
        target_content_version_uuid: Optional[str],
        proposed_text: str,
        limitations: Optional[dict],
        actor: dict,
    ) -> Any:
        """Create one proposed (draft) proposal in the caller's
        transaction."""
        principal = actor["principal"]
        now = datetime.datetime.now(datetime.timezone.utc)
        proposal = EnhancementProposalModel(
            partition_key=partition_key,
            proposal_uuid=uuid4().hex,
            site_uuid=site_uuid,
            insight_uuid=insight_uuid,
            baseline_content_version_uuid=baseline_content_version_uuid,
            target_content_version_uuid=target_content_version_uuid,
            proposed_text=proposed_text,
            limitations=limitations,
            status="proposed",
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(proposal)
        session.commit()
        return proposal

    def accept(
        self,
        session: Session,
        *,
        proposal: Any,
        insight: Any,
        actor: dict,
        expected_revision: Optional[int] = None,
    ) -> Any:
        """Flip the proposal to accepted under the CAS revision guard.

        The caller (mutation) verifies the stale-subject chain against
        the insight before entering; this commit-finalizes the status
        flip with the acting human principal recorded.
        """
        if (
            expected_revision is not None
            and int(expected_revision) != int(proposal.revision or 0)
        ):
            raise EngineError(
                STALE_SUBJECT,
                f"enhancement proposal {proposal.proposal_uuid!r} "
                f"changed since it was read (expected revision "
                f"{expected_revision}, found {proposal.revision})",
                {"proposal_uuid": str(proposal.proposal_uuid)},
            )
        if proposal.status != "proposed":
            raise EngineError(
                STALE_SUBJECT,
                f"enhancement proposal {proposal.proposal_uuid!r} is "
                f"no longer proposed (status {proposal.status!r})",
                {"proposal_uuid": str(proposal.proposal_uuid)},
            )
        if insight.partition_key != proposal.partition_key:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"insight {insight.insight_uuid!r} is not in the "
                "proposal's tenant partition",
            )
        if (
            insight.baseline_content_version_uuid is not None
            and str(insight.baseline_content_version_uuid)
            != str(proposal.baseline_content_version_uuid)
        ):
            raise EngineError(
                STALE_SUBJECT,
                f"insight {insight.insight_uuid!r} moved off the "
                f"baseline the proposal bound "
                f"({proposal.baseline_content_version_uuid!r}); the "
                "proposal is stale",
                {
                    "proposal_uuid": str(proposal.proposal_uuid),
                    "insight_uuid": str(insight.insight_uuid),
                },
            )
        proposal.status = "accepted"
        proposal.updated_by = actor["principal"]
        proposal.updated_at = datetime.datetime.now(datetime.timezone.utc)
        proposal.revision = int(proposal.revision or 0) + 1
        return proposal


__all__ = ["EnhancementProposalPGRepository"]
