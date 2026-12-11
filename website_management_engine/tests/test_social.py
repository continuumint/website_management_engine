# -*- coding: utf-8 -*-
"""E-09 social unit tests (SQLite-backed logic only; RLS certification
and migration acceptance live in test_social_pg.py).

Covers: the platform constraint (linkedin|x|bluesky, else CONFLICT),
the person-only link guard (agent principal FORBIDDEN) and the E-07
credential-reference hygiene, immutable hash-deduped freezing (stale
draft revision STALE_SUBJECT, draft edit -> different hash, decision
replay bound to the exact hash + destination), fenced publication
claims (no decision FORBIDDEN, wrong hash STALE_SUBJECT, one claim per
version+destination with retries replaying, E-SOC-01 per-destination
independence), fenced observation verdicts (wrong fence FORBIDDEN,
posted without provider ref CONFLICT, unknown parks
pending_reconciliation with verbatim evidence and no auto-failure,
failed is explicit, identical observation replays), and reconciliation
(posted resolves with the fence, not-found and still-ambiguous record
their finding but keep the publication pending, fenced retry of a
parked publication CONFLICT)."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from website_management_engine.models.postgresql import (
    ApprovalDecisionModel,
    DecisionRequestModel,
    SiteModel,
    SocialAccountConnectionModel,
    SocialPostDraftModel,
    SocialPostVersionModel,
    SocialPublicationModel,
    SocialPublicationObservationModel,
    TenantModel,
)
from website_management_engine.mutations.request_content_review import (
    RequestContentReview,
)
from website_management_engine.mutations.record_content_decision import (
    RecordContentDecision,
)
from website_management_engine.mutations.social import (
    BeginSocialPublication,
    CreateSocialPostDraft,
    FreezeSocialPostVersion,
    LinkSocialAccount,
    RecordSocialPublicationObservation,
    ReconcileSocialPublication,
)

pytestmark = pytest.mark.unit

PARTITION = "ep1#part1"
SITE = "site1"


def _info(partition=PARTITION, user_id="op#1", roles=("operator",)):
    return SimpleNamespace(
        context={
            "partition_key": partition,
            "user_id": user_id,
            "roles": list(roles),
        }
    )


def _seed_site(db_session, site_uuid=SITE):
    if (
        db_session.query(TenantModel)
        .filter_by(partition_key=PARTITION)
        .first()
        is None
    ):
        db_session.add(
            TenantModel(
                partition_key=PARTITION,
                tenant_uuid=uuid4().hex,
                tenant_name="acme-corp",
                gateway_endpoint_id="ep1",
                gateway_part_id="part1",
                status="active",
                hmac_secret_ref="test-secret-ref",
                revision=0,
                created_by="op#1",
                updated_by="op#1",
            )
        )
    tenant_uuid = (
        db_session.query(TenantModel.tenant_uuid)
        .filter_by(partition_key=PARTITION)
        .scalar()
    )
    if (
        db_session.query(SiteModel)
        .filter_by(partition_key=PARTITION, site_uuid=site_uuid)
        .first()
        is None
    ):
        db_session.add(
            SiteModel(
                partition_key=PARTITION,
                site_uuid=site_uuid,
                tenant_uuid=tenant_uuid,
                origin=f"https://{site_uuid}.example",
                allowed_locales=["en"],
                source_locale="en",
                authority_mode="git-shadow",
                revision=0,
                created_by="op#1",
                updated_by="op#1",
            )
        )
    db_session.commit()
    return site_uuid


def _create_draft(info=None, platform="linkedin", body="Launch day"):
    info = info or _info()
    result = CreateSocialPostDraft.mutate(
        None,
        info,
        site_uuid=SITE,
        platform=platform,
        body=body,
        media_refs=["media://hero.png"],
        link_metadata={"url": "https://acme.example"},
    )
    assert result.error is None
    return result.social_post_draft


def _freeze(draft_uuid, info=None, revision=0):
    result = FreezeSocialPostVersion.mutate(
        None, info or _info(), draft_uuid=draft_uuid, expected_draft_revision=revision
    )
    return result


def _approve(db_session, version_uuid, post_hash, destination, actor_info=None):
    """The existing v0.3 approval path: a pending review request exists
    after freeze (or requestContentReview), decided through
    recordContentDecision with the exact hash and destination."""
    request = (
        db_session.query(DecisionRequestModel)
        .filter_by(
            partition_key=PARTITION,
            subject_uuid=version_uuid,
            status="pending",
        )
        .first()
    )
    if request is None:
        reviewed = RequestContentReview.mutate(
            None,
            _info(),
            subject_type="social_post_version",
            subject_uuid=version_uuid,
        )
        assert reviewed.error is None
        request = (
            db_session.query(DecisionRequestModel)
            .filter_by(partition_key=PARTITION, subject_uuid=version_uuid, status="pending")
            .first()
        )
    assert request is not None
    decided = RecordContentDecision.mutate(
        None,
        actor_info or _info(),
        request_uuid=request.request_uuid,
        action="approve",
        destination=destination,
        subject_hash=post_hash,
    )
    assert decided.error is None, decided.error
    return decided.decision


def _begin(version, destination, info=None, post_hash=None):
    return BeginSocialPublication.mutate(
        None,
        info or _info(),
        version_uuid=version.version_uuid,
        destination=destination,
        expected_post_hash=post_hash or version.post_hash,
    )


def test_link_social_account_is_person_only(db_session):
    _seed_site(db_session)
    agent = LinkSocialAccount.mutate(
        None,
        _info(user_id="agent:runtime"),
        site_uuid=SITE,
        platform="linkedin",
        account_handle="acme-hq",
        credential_ref="gateway://social/linkedin",
    )
    assert agent.error is not None
    assert agent.error.code.name == "FORBIDDEN"
    editor_bind = LinkSocialAccount.mutate(
        None,
        _info(user_id="person#1", roles=("editor",)),
        site_uuid=SITE,
        platform="linkedin",
        account_handle="acme-hq",
        credential_ref="gateway://social/linkedin",
    )
    assert editor_bind.error is not None
    assert editor_bind.error.code.name == "FORBIDDEN"


def test_link_social_account_rejects_secret_shaped_credentials(db_session):
    _seed_site(db_session)
    for bad_ref in ("ghp_" + "a" * 36, "b" * 40, "a b c with spaces"):
        result = LinkSocialAccount.mutate(
            None,
            _info(),
            site_uuid=SITE,
            platform="x",
            account_handle="acme",
            credential_ref=bad_ref,
        )
        assert result.error is not None
        assert result.error.code.name == "CONFLICT"
        assert (
            db_session.query(SocialAccountConnectionModel)
            .filter_by(partition_key=PARTITION)
            .count()
            == 0
        )


def test_link_social_account_replays_mapping(db_session):
    _seed_site(db_session)
    first = LinkSocialAccount.mutate(
        None,
        _info(),
        site_uuid=SITE,
        platform="bluesky",
        account_handle="acme.bsky",
        credential_ref="gateway://social/bluesky",
        mapping_notes={"provisioning": "manual"},
    )
    assert first.error is None
    again = LinkSocialAccount.mutate(
        None,
        _info(),
        site_uuid=SITE,
        platform="bluesky",
        account_handle="acme.bsky",
        credential_ref="gateway://social/bluesky",
        mapping_notes={"provisioning": "manual"},
    )
    assert again.error is None
    assert again.replayed is True
    assert (
        db_session.query(SocialAccountConnectionModel)
        .filter_by(partition_key=PARTITION)
        .count()
        == 1
    )


def test_draft_platform_constraint(db_session):
    _seed_site(db_session)
    bad = CreateSocialPostDraft.mutate(
        None,
        _info(),
        site_uuid=SITE,
        platform="tiktok",
        body="hello",
        media_refs=[],
    )
    assert bad.error is not None
    assert bad.error.code.name == "CONFLICT"
    assert db_session.query(SocialPostDraftModel).count() == 0


def test_freeze_rejects_stale_draft_revision(db_session):
    _seed_site(db_session)
    draft = _create_draft()
    result = _freeze(draft.draft_uuid, revision=7)
    assert result.error is not None
    assert result.error.code.name == "STALE_SUBJECT"
    assert db_session.query(SocialPostVersionModel).count() == 0


def test_freeze_dedupes_identical_content(db_session):
    _seed_site(db_session)
    draft = _create_draft()
    first = _freeze(draft.draft_uuid, revision=0)
    assert first.error is None
    second = _freeze(draft.draft_uuid, revision=0)
    assert second.error is None
    assert second.replayed is True
    assert second.social_post_version.version_uuid == first.social_post_version.version_uuid


def test_draft_edit_freezes_to_new_hash(db_session):
    _seed_site(db_session)
    draft = _create_draft()
    first = _freeze(draft.draft_uuid).social_post_version
    draft_row = (
        db_session.query(SocialPostDraftModel)
        .filter_by(partition_key=PARTITION, draft_uuid=draft.draft_uuid)
        .one()
    )
    draft_row.body = "Edited launch message"
    draft_row.revision = 1
    db_session.commit()
    edited = _freeze(draft.draft_uuid, revision=1)
    second = edited.social_post_version
    assert edited.error is None
    assert edited.replayed is not True
    assert second.version_uuid != first.version_uuid
    assert second.post_hash != first.post_hash
    # Decisions bind the exact hash: the old hash authorizes nothing.
    request = (
        db_session.query(DecisionRequestModel)
        .filter_by(
            partition_key=PARTITION,
            subject_uuid=first.version_uuid,
            status="pending",
        )
        .one()
    )
    assert request.subject_hash == first.post_hash
    stale = RecordContentDecision.mutate(
        None,
        _info(),
        request_uuid=request.request_uuid,
        action="approve",
        destination="linkedin",
        subject_hash=second.post_hash,
    )
    assert stale.error is not None
    assert stale.error.code.name == "STALE_SUBJECT"
    assert second.platform == first.platform == "linkedin"


def test_begin_requires_decision_bound_to_hash_and_destination(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    unauthorized = _begin(version, "linkedin")
    assert unauthorized.error is not None
    assert unauthorized.error.code.name == "FORBIDDEN"
    assert db_session.query(SocialPublicationModel).count() == 0
    wrong_destination = _approve(
        db_session, version.version_uuid, version.post_hash, "x"
    )
    assert wrong_destination is not None
    mismatched = _begin(version, "linkedin")
    assert mismatched.error is not None
    assert mismatched.error.code.name == "FORBIDDEN"


def test_begin_rejects_destination_platform_mismatch(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "x")
    result = _begin(version, "x:acme")
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"
    invalid_platform = _begin(version, "linkedin:acme", post_hash="f" * 64)
    assert invalid_platform.error is not None
    assert invalid_platform.error.code.name == "STALE_SUBJECT"


def test_begin_rejects_wrong_expected_hash(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    result = _begin(version, "linkedin", post_hash="f" * 64)
    assert result.error is not None
    assert result.error.code.name == "STALE_SUBJECT"
    assert db_session.query(SocialPublicationModel).count() == 0


def test_begin_claims_one_fence_per_destination_and_replays(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    first = _begin(version, "linkedin")
    assert first.error is None
    claim = first.social_publication
    assert claim.status == "running"
    assert claim.fence_token
    retry = _begin(version, "linkedin")
    assert retry.error is None
    assert retry.replayed is True
    assert retry.social_publication.fence_token is None
    assert retry.social_publication.publication_uuid == claim.publication_uuid
    assert (
        db_session.query(SocialPublicationModel)
        .filter_by(partition_key=PARTITION)
        .count()
        == 1
    )


def test_e_soc_01_destinations_are_independent(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin:acme-primary")
    review = RequestContentReview.mutate(
        None,
        _info(),
        subject_type="social_post_version",
        subject_uuid=version.version_uuid,
    )
    assert review.error is None
    _approve(
        db_session,
        version.version_uuid,
        version.post_hash,
        "linkedin:acme-secondary",
    )
    first = _begin(version, "linkedin:acme-primary").social_publication
    second = _begin(version, "linkedin:acme-secondary").social_publication
    assert first.publication_uuid != second.publication_uuid

    posted = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=first.publication_uuid,
        fence_token=first.fence_token,
        result="posted",
        provider_refs=["urn:li:share:123"],
        observation={"url": "https://linkedin.example/123"},
    )
    assert posted.error is None
    assert posted.social_publication.status == "posted"
    unknown = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=second.publication_uuid,
        fence_token=second.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"provider": "linkedin", "note": "timeout"},
    )
    assert unknown.error is None
    assert unknown.social_publication.status == "pending_reconciliation"
    assert unknown.social_publication.observation_evidence == {
        "provider": "linkedin",
        "note": "timeout",
    }
    fresh_first = (
        db_session.query(SocialPublicationModel)
        .filter_by(
            partition_key=PARTITION, publication_uuid=first.publication_uuid
        )
        .one()
    )
    fresh_second = (
        db_session.query(SocialPublicationModel)
        .filter_by(
            partition_key=PARTITION, publication_uuid=second.publication_uuid
        )
        .one()
    )
    assert fresh_first.status == "posted"
    assert fresh_second.status == "pending_reconciliation"


def test_observation_wrong_fence_is_forbidden(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    result = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token="forged",
        result="posted",
        provider_refs=["urn:li:share:1"],
        observation={"url": "x"},
    )
    assert result.error is not None
    assert result.error.code.name == "FORBIDDEN"


def test_observation_posted_requires_provider_ref(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    result = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="posted",
        provider_refs=[],
        observation={"url": "x"},
    )
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"


def test_observation_failed_is_explicit(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    result = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="failed",
        provider_refs=[],
        observation={"reason": "rate_limited"},
    )
    assert result.error is None
    assert result.social_publication.status == "failed"
    assert result.social_publication.outcome == "failed"
    assert result.social_publication.observation_evidence == {
        "reason": "rate_limited"
    }


def test_observation_replays_identical_hash(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    first = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"provider": "x", "trace": "t1"},
    )
    assert first.error is None
    assert first.replayed is not True
    second = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"trace": "t1", "provider": "x"},
    )
    assert second.error is None
    assert second.replayed is True
    assert (
        db_session.query(SocialPublicationObservationModel)
        .filter_by(partition_key=PARTITION, publication_uuid=claim.publication_uuid)
        .count()
        == 1
    )


def test_fenced_retry_of_parked_publication_conflicts(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    parked = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"kind": "unknown"},
    )
    assert parked.error is None
    retry = RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="posted",
        provider_refs=["urn:li:share:9"],
        observation={"kind": "posted", "attempt": 2},
    )
    assert retry.error is not None
    assert retry.error.code.name == "CONFLICT"


def test_reconcile_posted_resolves_while_missing_stays_pending(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"kind": "unknown"},
    )
    reconciled = ReconcileSocialPublication.mutate(
        None,
        _info(user_id="person#reconciler"),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        finding="posted",
        provider_refs=["urn:li:share:42"],
        evidence={"source": "provider console"},
    )
    assert reconciled.error is None
    row = (
        db_session.query(SocialPublicationModel)
        .filter_by(partition_key=PARTITION, publication_uuid=claim.publication_uuid)
        .one()
    )
    assert row.status == "posted"
    assert row.outcome == "posted"
    assert row.provider_refs == ["urn:li:share:42"]
    assert row.reconciliation["finding"] == "posted"
    assert row.reconciliation["complete"] is True

    observation = RecordSocialPublicationObservation.mutate.__name__
    draft2 = _create_draft(platform="x", body="Second post")
    version2 = _freeze(draft2.draft_uuid).social_post_version
    assert version2.platform == "x"
    _approve(db_session, version2.version_uuid, version2.post_hash, "x")
    claim2 = _begin(version2, "x").social_publication
    RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim2.publication_uuid,
        fence_token=claim2.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"kind": "unknown", "attempt": 1},
    )
    still_pending = ReconcileSocialPublication.mutate(
        None,
        _info(user_id="person#reconciler"),
        publication_uuid=claim2.publication_uuid,
        fence_token=claim2.fence_token,
        finding="not-found",
        provider_refs=[],
        evidence={"searched": True},
    )
    assert still_pending.error is None
    row2 = (
        db_session.query(SocialPublicationModel)
        .filter_by(partition_key=PARTITION, publication_uuid=claim2.publication_uuid)
        .one()
    )
    assert row2.status == "pending_reconciliation"
    assert row2.outcome is None
    assert row2.reconciliation["finding"] == "not-found"
    assert row2.reconciliation["complete"] is False
    assert row2.reconciliation["evidence"] == {"searched": True}
    ambiguous = ReconcileSocialPublication.mutate(
        None,
        _info(user_id="person#reconciler"),
        publication_uuid=claim2.publication_uuid,
        fence_token=claim2.fence_token,
        finding="still-ambiguous",
        provider_refs=[],
        evidence={"note": "provider outage"},
    )
    assert ambiguous.error is None
    row2 = (
        db_session.query(SocialPublicationModel)
        .filter_by(partition_key=PARTITION, publication_uuid=claim2.publication_uuid)
        .one()
    )
    assert row2.status == "pending_reconciliation"
    assert row2.reconciliation["finding"] == "still-ambiguous"


def test_reconcile_applies_only_to_parked_publications(db_session):
    _seed_site(db_session)
    draft = _create_draft(platform="linkedin")
    version = _freeze(draft.draft_uuid).social_post_version
    _approve(db_session, version.version_uuid, version.post_hash, "linkedin")
    claim = _begin(version, "linkedin").social_publication
    RecordSocialPublicationObservation.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        result="posted",
        provider_refs=["urn:li:share:7"],
        observation={"url": "https://linkedin.example/7"},
    )
    result = ReconcileSocialPublication.mutate(
        None,
        _info(),
        publication_uuid=claim.publication_uuid,
        fence_token=claim.fence_token,
        finding="not-found",
        provider_refs=[],
        evidence={},
    )
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"
