# -*- coding: utf-8 -*-
"""requestContentReview (frozen contract): create one DecisionRequest
over an exact content subject (E-05).

The request pins the subject's content hash at creation time; a later
decision presenting a different hash is STALE_SUBJECT. A still-pending
request over the same subject replays instead of duplicating."""
from __future__ import print_function

from typing import Any

from graphene import Boolean, Field, Mutation, String

from ..handlers.config import Config
from ..models.repositories import get_repo
from ..types.decision_request import DecisionRequestType
from ..types.engine_error import EngineErrorType
from ..utils.actors import authorize
from ..utils.errors import TENANT_SCOPE_INVALID, EngineError
from ..utils.rls import set_rls_context
from .common import error_payload

REVIEW_SUBJECT_TYPES = ("content_version", "social_post_version")


class RequestContentReview(Mutation):
    decision_request = Field(DecisionRequestType)
    replayed = Boolean()
    error = Field(EngineErrorType)

    class Arguments:
        subject_type = String(required=False)
        subject_uuid = String(required=True)
        request_type = String(required=False)

    @staticmethod
    def mutate(root: Any, info: Any, **kwargs: Any) -> "RequestContentReview":
        try:
            actor = authorize(info, "requestContentReview")
            partition = actor["partition_key"]
            subject_type = str(kwargs.get("subject_type") or "content_version")
            if subject_type not in REVIEW_SUBJECT_TYPES:
                raise EngineError(
                    TENANT_SCOPE_INVALID,
                    f"unsupported review subject_type {subject_type!r}",
                )
            if subject_type == "social_post_version":
                version_repo = get_repo("social_post_version")
                version_row = version_repo.get(
                    partition_key=partition,
                    version_uuid=str(kwargs["subject_uuid"]),
                )
                if version_row is None:
                    raise EngineError(
                        TENANT_SCOPE_INVALID,
                        "the requested social post version does not exist "
                        "in this tenant partition",
                    )
                subject_hash = version_row["post_hash"]
                default_request_type = "social_post_review"
            else:
                version_repo = get_repo("content_version")
                version_row = version_repo.get(
                    partition_key=partition,
                    version_uuid=str(kwargs["subject_uuid"]),
                )
                if version_row is None:
                    raise EngineError(
                        TENANT_SCOPE_INVALID,
                        "the requested content version does not exist in "
                        "this tenant partition",
                    )
                subject_hash = version_row["content_hash"]
                default_request_type = "content_review"
            session = Config.db_session
            set_rls_context(session, partition)
            request_row, replayed = get_repo("decision_request").submit_request(
                session,
                partition_key=partition,
                site_uuid=version_row["site_uuid"],
                subject_type=subject_type,
                subject_uuid=str(kwargs["subject_uuid"]),
                subject_hash=subject_hash,
                request_type=str(
                    kwargs.get("request_type") or default_request_type
                ),
                actor=actor,
            )
            session.commit()
            return RequestContentReview(
                decision_request=get_repo("decision_request").get_type(
                    info, request_row
                ),
                replayed=replayed,
                error=None,
            )
        except Exception as exc:  # structured-payload contract boundary
            return RequestContentReview(error=error_payload(exc))


__all__ = ["RequestContentReview"]
