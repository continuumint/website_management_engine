# -*- coding: utf-8 -*-
"""acceptEnhancementProposal (E-08, phase 7): the human-only decision
surface over enhancement proposals.

Guards, in order: agent or scheduler principals are rejected
structurally, even with a misleading human role; a caller-supplied
approved_by is rejected because the acting principal is the only
acceptance authority; the proposal's CAS revision must match, and the
proposal's insight/baseline chain must be unchanged since the
proposal was made — all STALE_SUBJECT.

Acceptance writes the reviewable draft through the existing content
draft path (putContentDraft semantics, using the proposal's target
version when bound, otherwise the baseline version) and flips the
proposal to ``accepted``. It never creates a content version, never
publishes, and never grants any release authorization.
"""
from __future__ import print_function

from typing import Any

from graphene import Field, Int, Mutation, ID, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.content import ContentDocumentType, LocaleContentType
from ..types.engine_error import EngineErrorType
from ..types.insight import EnhancementProposalType
from ..utils.actors import authorize
from ..utils.errors import FORBIDDEN, STALE_SUBJECT, EngineError
from ..utils.rls import set_rls_context
from .common import error_payload


def _draft_content_version(
    session: Any, partition_key: str, proposal: Any
) -> Any:
    """The content version whose document the acceptance revises: the
    bound target version when present, otherwise the baseline."""
    version_repo = get_repo("content_version")
    target = getattr(proposal, "target_content_version_uuid", None)
    if target:
        version = version_repo.require(partition_key, str(target))
    else:
        version = version_repo.require(
            partition_key, str(proposal.baseline_content_version_uuid)
        )
    if version is None or version.partition_key != partition_key:
        raise EngineError(
            STALE_SUBJECT,
            "the version the proposal was bound to is gone; the "
            "proposal is stale",
        )
    return version


class AcceptEnhancementProposal(Mutation):
    enhancement_proposal = Field(EnhancementProposalType)
    content_document = Field(ContentDocumentType)
    locale_content = Field(LocaleContentType)
    error = Field(EngineErrorType)

    class Arguments:
        proposal_uuid = ID(required=True)
        expected_revision = Int(required=False)
        # Accepted as an argument only so the guard can reject it:
        # authority is the gateway principal, never a claimed name.
        approved_by = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "AcceptEnhancementProposal":
        try:
            actor = authorize(info, "acceptEnhancementProposal")
            if kwargs.get("approved_by"):
                raise EngineError(
                    FORBIDDEN,
                    "approved_by is not accepted; the acceptance "
                    "authority is the authenticated gateway principal "
                    f"{actor['principal']!r}",
                )
            partition = actor["partition_key"]
            session = Config.db_session
            set_rls_context(session, partition)
            proposal_repo = get_repo("enhancement_proposal")
            proposal = proposal_repo.require(
                partition, str(kwargs["proposal_uuid"])
            )
            if (
                kwargs.get("expected_revision") is not None
                and int(kwargs["expected_revision"])
                != int(proposal.revision or 0)
            ):
                raise EngineError(
                    STALE_SUBJECT,
                    f"enhancement proposal {proposal.proposal_uuid!r} "
                    f"changed since it was read (expected revision "
                    f"{kwargs['expected_revision']}, found "
                    f"{proposal.revision})",
                    {"proposal_uuid": str(proposal.proposal_uuid)},
                )
            insight_repo = get_repo("content_insight")
            insight = insight_repo.require(
                partition, str(proposal.insight_uuid)
            )
            document_repo = get_repo("content_document")
            version = _draft_content_version(session, partition, proposal)
            # The proposal is only as good as the chain it bound:
            # a changed insight baseline invalidates it. An insight
            # that recorded no baseline leaves the proposal's own
            # binding authoritative.
            if (
                insight.baseline_content_version_uuid is not None
                and str(insight.baseline_content_version_uuid)
                != str(proposal.baseline_content_version_uuid)
            ):
                raise EngineError(
                    STALE_SUBJECT,
                    f"insight {proposal.insight_uuid!r} moved off the "
                    f"baseline the proposal bound "
                    f"({proposal.baseline_content_version_uuid!r}); "
                    "the proposal is stale",
                    {
                        "proposal_uuid": str(proposal.proposal_uuid),
                        "insight_uuid": str(proposal.insight_uuid),
                    },
                )
            document, locale_content = document_repo.put_draft(
                session,
                partition_key=partition,
                site_uuid=proposal.site_uuid,
                collection_uuid=None,
                document_uuid=version.document_uuid,
                slug=None,
                title=None,
                document_type=None,
                locale=version.locale,
                content={"body": str(proposal.proposed_text)},
                actor=actor,
                expected_revision=None,
            )
            proposal_repo.accept(
                session,
                proposal=proposal,
                insight=insight,
                actor=actor,
            )
            session.commit()
            return AcceptEnhancementProposal(
                enhancement_proposal=proposal_repo.get_type(info, proposal),
                content_document=document_repo.get_type(info, document),
                locale_content=get_repo("locale_content").get_type(
                    info, locale_content
                ),
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return AcceptEnhancementProposal(error=error_payload(exc))


__all__ = ["AcceptEnhancementProposal"]
