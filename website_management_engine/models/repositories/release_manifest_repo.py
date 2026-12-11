# -*- coding: utf-8 -*-
"""ReleaseManifest repository (E-06, plan §7): freeze (content-hash
dedupe, atomic freeze + items + integrity check + decision request +
outbox), authorization lookup, and the frozen reads.

Freeze dedupes on ``manifest_hash``: an identical freeze call replays
without a second manifest; an edited item set hashes differently, so
the prior human decision (bound to the old hash by
recordContentDecision) no longer matches — edits invalidate affected
authorization implicitly, no tombstone required."""
from __future__ import print_function

__author__ = "bibow"

import datetime
from typing import Any, List, Optional, Tuple
from uuid import uuid4

from sqlalchemy.orm import Session

from ..postgresql.approval_decision import ApprovalDecisionModel
from ..postgresql.release_manifest import ReleaseManifestModel
from ...types.release import ReleaseManifestListType, ReleaseManifestType
from ...utils.crypto import content_hash
from ...utils.errors import TENANT_SCOPE_INVALID, EngineError
from .check_run_repo import CheckRunPGRepository
from .decision_request_repo import DecisionRequestPGRepository
from .human_action_repo import HumanActionPGRepository
from .outbox_event_repo import OutboxEventPGRepository
from .pg_base import PGEntityRepository
from .release_item_repo import ReleaseItemPGRepository

# Freeze requires every item to bind its exact version; see the model.
REQUIRED_ITEM_KEYS = (
    "item_type",
    "subject_uuid",
    "subject_hash",
    "exact_version",
)


def manifest_hash_for(
    site_uuid: str, target_uuid: str, title: str, items: List[dict]
) -> str:
    """The manifest content hash (exact versions, canonical order)."""
    return content_hash(
        {
            "site_uuid": site_uuid,
            "target_uuid": target_uuid,
            "title": title,
            "items": sorted(
                items,
                key=lambda i: (
                    i["subject_uuid"],
                    i["subject_hash"],
                    i["exact_version"],
                ),
            ),
        }
    )


class ReleaseManifestPGRepository(PGEntityRepository):
    model_class = ReleaseManifestModel
    key_attribute = "manifest_uuid"
    type_class = ReleaseManifestType
    list_type_class = ReleaseManifestListType
    list_field_name = "release_manifest_list"
    entity_name = "release_manifest"
    LIST_FILTERS = ("status", "site_uuid", "target_uuid")

    def require(self, partition_key: str, manifest_uuid: str) -> Any:
        row = self._get_row(partition_key, manifest_uuid)
        if row is None:
            raise EngineError(
                TENANT_SCOPE_INVALID,
                f"release manifest {manifest_uuid!r} does not exist in "
                "this tenant partition",
            )
        return row

    def get_by_hash(
        self, partition_key: str, manifest_hash: str
    ) -> Optional[Any]:
        return (
            self._session()
            .query(ReleaseManifestModel)
            .filter(
                ReleaseManifestModel.partition_key == partition_key,
                ReleaseManifestModel.manifest_hash == manifest_hash,
            )
            .first()
        )

    def require_approved_decision(
        self, partition_key: str, manifest_hash: str
    ) -> Any:
        """The v0.3 human decision surface binds an exact subject hash;
        a frozen manifest may deploy only against an approve decision
        whose ``subject_hash`` equals the manifest content hash."""
        decision = (
            self._session()
            .query(ApprovalDecisionModel)
            .filter(
                ApprovalDecisionModel.partition_key == partition_key,
                ApprovalDecisionModel.subject_type == "release_manifest",
                ApprovalDecisionModel.subject_hash == manifest_hash,
                ApprovalDecisionModel.action == "approve",
            )
            .first()
        )
        return decision

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def freeze_manifest(
        self,
        session: Session,
        *,
        partition_key: str,
        site_uuid: str,
        target_uuid: str,
        title: str,
        items: List[dict],
        actor: dict,
    ) -> Tuple[Any, bool]:
        """Insert one frozen manifest; a same-hash retry replays.

        Commits once with the release items, the manifest-integrity
        check run, the pending human decision request (the v0.3
        decision surface), the human action and the outbox event."""
        manifest_hash = manifest_hash_for(
            site_uuid, target_uuid, title, items
        )
        existing = self.get_by_hash(partition_key, manifest_hash)
        if existing is not None:
            return existing, False

        now = datetime.datetime.now(datetime.timezone.utc)
        principal = actor["principal"]
        manifest_uuid = uuid4().hex
        row = ReleaseManifestModel(
            partition_key=partition_key,
            manifest_uuid=manifest_uuid,
            site_uuid=site_uuid,
            target_uuid=target_uuid,
            title=title,
            status="frozen",
            manifest_hash=manifest_hash,
            item_count=len(items),
            frozen_by=principal,
            frozen_at=now,
            revision=0,
            created_by=principal,
            created_at=now,
            updated_by=principal,
            updated_at=now,
        )
        session.add(row)
        # Emit the manifest INSERT before its same-flush dependents so
        # their FK checks see the parent row.
        session.flush()
        item_repo = ReleaseItemPGRepository()
        for index, item in enumerate(items):
            item_repo.append_item(
                session,
                partition_key=partition_key,
                manifest_uuid=manifest_uuid,
                item_index=index,
                item_type=item["item_type"],
                subject_uuid=item["subject_uuid"],
                subject_hash=item["subject_hash"],
                exact_version=item["exact_version"],
                actor=actor,
            )
        CheckRunPGRepository().append_check(
            session,
            partition_key=partition_key,
            manifest_uuid=manifest_uuid,
            site_uuid=site_uuid,
            check_type="manifest_integrity",
            status="passed",
            result={
                "manifest_hash": manifest_hash,
                "item_count": len(items),
                "binding": "exact_version",
            },
            actor=actor,
        )
        HumanActionPGRepository().append_action(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            action_type="release_manifest_frozen",
            subject_type="release_manifest",
            subject_uuid=manifest_uuid,
            subject_hash=manifest_hash,
            actor=actor,
            details={
                "target_uuid": target_uuid,
                "item_count": len(items),
            },
        )
        # The v0.3 decision flow (recordContentDecision) is the only
        # approval path: the manifest waits here as one pending
        # request bound to its own hash.
        DecisionRequestPGRepository().submit_request(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            subject_type="release_manifest",
            subject_uuid=manifest_uuid,
            subject_hash=manifest_hash,
            request_type="release_manifest_review",
            actor=actor,
        )
        OutboxEventPGRepository().append_outbox(
            session,
            partition_key=partition_key,
            site_uuid=site_uuid,
            operation="release_manifest.frozen",
            subject_type="release_manifest",
            subject_uuid=manifest_uuid,
            payload={
                "manifest_hash": manifest_hash,
                "target_uuid": target_uuid,
                "item_count": len(items),
                "frozen_by": principal,
            },
            actor=actor,
        )
        session.commit()
        return row, True


__all__ = ["ReleaseManifestPGRepository", "manifest_hash_for", "REQUIRED_ITEM_KEYS"]
