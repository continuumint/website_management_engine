# -*- coding: utf-8 -*-
"""E-08 improvement/operations unit tests (SQLite-backed logic only;
RLS certification and migration acceptance live in
test_improvement_operations_pg.py).

Covers: the GEO status constraint (invalid -> CONFLICT), E-ANA-01
persistence (unavailable/not-checked stored verbatim, citation refs
recorded as provenance), idempotent observation replay, in-partition
evidence existence on createContentInsight (missing -> CONFLICT,
foreign partition -> TENANT_SCOPE_INVALID, windows+confounders
verbatim), proposal draft bindings, the human-only acceptance guard
(agent -> FORBIDDEN, approved_by argument -> FORBIDDEN, stale revision
/ changed insight baseline -> STALE_SUBJECT), acceptance creating a
reviewable draft while creating no content version, and
provisioning-mapping replay."""
from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from website_management_engine.models.postgresql import (
    ContentDocumentModel,
    ContentInsightModel,
    ContentVersionModel,
    EnhancementProposalModel,
    GEOObservationModel,
    InsightEvidenceModel,
    SiteModel,
    TenantModel,
)
from website_management_engine.mutations.accept_enhancement_proposal import (
    AcceptEnhancementProposal,
)
from website_management_engine.mutations.improvement import (
    AssignDomain,
    CreateContentInsight,
    CreateEnhancementProposal,
    LinkGithubRepository,
    RecordGEOObservation,
)

pytestmark = pytest.mark.unit

PARTITION = "ep1#part1"
OTHER_PARTITION = "ep9#part9"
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
                allowed_locales=["en", "fr"],
                source_locale="en",
                authority_mode="git-shadow",
                revision=0,
                created_by="op#1",
                updated_by="op#1",
            )
        )
    db_session.commit()
    return site_uuid


def _seed_content_version(
    db_session, site_uuid=SITE, partition_key=PARTITION, locale="en"
):
    document_uuid, version_uuid = uuid4().hex, uuid4().hex
    db_session.add(
        ContentDocumentModel(
            partition_key=partition_key,
            document_uuid=document_uuid,
            site_uuid=site_uuid,
            collection_uuid=uuid4().hex,
            slug=f"page-{version_uuid[:8]}",
            title="Enhancement baseline page",
            document_type="page",
            source="manual",
            revision=0,
            created_by="op#1",
            updated_by="op#1",
        )
    )
    db_session.add(
        ContentVersionModel(
            partition_key=partition_key,
            version_uuid=version_uuid,
            site_uuid=site_uuid,
            document_uuid=document_uuid,
            locale_content_uuid=uuid4().hex,
            locale=locale,
            version_no=1,
            content_hash="a" * 64,
            content={"body": "fixture"},
            source_type="manual",
            revision=0,
            created_by="op#1",
            updated_by="op#1",
        )
    )
    db_session.commit()
    return version_uuid


def _record_observation(info=None, recorded_at="2026-12-09T00:00:00+00:00",
                        status="unavailable", **overrides):
    args = {
        "site_uuid": SITE,
        "query_cohort": "how to draft website copy",
        "status": status,
        "citation_refs": ["https://example.com/cite/1"],
        "observed_at": recorded_at,
    }
    args.update(overrides)
    return RecordGEOObservation.mutate(None, info or _info(), **args)


# ----------------------------------------------------------------------
# GEO observations
# ----------------------------------------------------------------------

def test_geo_observation_rejects_invalid_status(db_session):
    _seed_site(db_session)
    result = _record_observation(status="ranked-first")
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"
    assert db_session.query(GEOObservationModel).count() == 0


def test_geo_observation_persists_unavailability_verbatim(db_session):
    _seed_site(db_session)
    for status in ("unavailable", "not-checked"):
        result = _record_observation(
            status=status,
            query_cohort=f"cohort-{status}",
        )
        assert result.error is None, result.error
    rows = (
        db_session.query(GEOObservationModel)
        .order_by(GEOObservationModel.status)
        .all()
    )
    assert [row.status for row in rows] == ["not-checked", "unavailable"]
    for row in rows:
        # E-ANA-01: the unavailability state persists exactly as
        # reported; no visibility score, no zero, nothing derived.
        assert row.observation_hash
        assert row.citation_refs == ["https://example.com/cite/1"]
    surface_columns = {c.name for c in GEOObservationModel.__table__.columns}
    assert not {"score", "rank", "visibility"} & surface_columns


def test_geo_observation_replays_identical_call(db_session):
    _seed_site(db_session)
    first = _record_observation()
    assert first.error is None, first.error
    second = _record_observation()
    assert second.error is None, second.error
    assert first.geo_observation.observation_uuid
    assert (
        second.geo_observation.observation_uuid
        == first.geo_observation.observation_uuid
    )
    assert second.replayed is True
    assert db_session.query(GEOObservationModel).count() == 1


# ----------------------------------------------------------------------
# Content insights + evidence joins
# ----------------------------------------------------------------------

def _record_seeded_observation(db_session, partition_key=PARTITION):
    row = GEOObservationModel(
        partition_key=partition_key,
        observation_uuid=uuid4().hex,
        site_uuid=SITE,
        query_cohort="cohort",
        status="cited",
        citation_refs=[],
        observation_hash=uuid4().hex,
        revision=0,
        created_by="op#1",
        updated_by="op#1",
    )
    db_session.add(row)
    return row


def _create_insight(info=None, geo_uuid=None, snapshot_uuid=None, **overrides):
    args = {
        "site_uuid": SITE,
        "hypothesis": "docs pages gain citations after restructure",
        "metrics_snapshot_uuids": [snapshot_uuid] if snapshot_uuid else [],
        "geo_observation_uuids": [geo_uuid] if geo_uuid else [],
        "baseline_window_start": "2026-11-01T00:00:00+00:00",
        "baseline_window_end": "2026-11-30T00:00:00+00:00",
        "comparison_window_start": "2026-12-01T00:00:00+00:00",
        "comparison_window_end": "2026-12-31T00:00:00+00:00",
        "confounder_notes": {
            "paid": "two campaigns ran in November",
            "social": "quiet",
            "seasonality": "holiday spike expected",
        },
    }
    args.update(overrides)
    return CreateContentInsight.mutate(None, info or _info(), **args)


def test_content_insight_missing_evidence_is_conflict(db_session):
    _seed_site(db_session)
    result = _create_insight(geo_uuid="missing-obs-uuid")
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"
    db_session.rollback()
    assert db_session.query(ContentInsightModel).count() == 0
    assert db_session.query(InsightEvidenceModel).count() == 0


def test_content_insight_foreign_partition_evidence_rejected(db_session):
    _seed_site(db_session)
    foreign = _record_seeded_observation(db_session, OTHER_PARTITION)
    db_session.commit()
    result = _create_insight(geo_uuid=foreign.observation_uuid)
    assert result.error is not None
    assert result.error.code.name == "TENANT_SCOPE_INVALID"
    db_session.rollback()
    assert db_session.query(ContentInsightModel).count() == 0


def test_content_insight_persists_windows_and_confounders_verbatim(db_session):
    _seed_site(db_session)
    version_uuid = _seed_content_version(db_session)
    observation = _record_seeded_observation(db_session)
    db_session.commit()
    result = _create_insight(
        geo_uuid=observation.observation_uuid,
        baseline_content_version_uuid=version_uuid,
    )
    assert result.error is None, result.error
    insight = result.content_insight
    assert insight.baseline_window_start.isoformat() == (
        "2026-11-01T00:00:00+00:00"
    )
    assert insight.comparison_window_end.isoformat() == (
        "2026-12-31T00:00:00+00:00"
    )
    assert insight.confounder_notes["paid"] == "two campaigns ran in November"
    assert insight.baseline_content_version_uuid == version_uuid
    joins = (
        db_session.query(InsightEvidenceModel)
        .filter_by(insight_uuid=insight.insight_uuid)
        .all()
    )
    assert [(j.evidence_type, j.evidence_uuid) for j in joins] == [
        ("geo_observation", observation.observation_uuid)
    ]


def test_content_insight_window_order_validated(db_session):
    _seed_site(db_session)
    result = _create_insight(
        baseline_window_start="2026-12-01T00:00:00+00:00",
        baseline_window_end="2026-11-01T00:00:00+00:00",
    )
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"


# ----------------------------------------------------------------------
# Enhancement proposals + acceptance
# ----------------------------------------------------------------------

def _create_proposal(db_session, insight_uuid, baseline_uuid, **overrides):
    _seed_site(db_session)
    args = {
        "site_uuid": SITE,
        "insight_uuid": insight_uuid,
        "baseline_content_version_uuid": baseline_uuid,
        "proposed_text": "Restructure the docs page body.",
        "limitations": {"no_causal_claim": "before/after is observed data"},
    }
    args.update(overrides)
    return CreateEnhancementProposal.mutate(None, _info(), **args)


def _proposed_chain(db_session):
    baseline = _seed_content_version(db_session)
    observation = _record_seeded_observation(db_session)
    db_session.commit()
    insight_result = _create_insight(
        geo_uuid=observation.observation_uuid,
        baseline_content_version_uuid=baseline,
    )
    assert insight_result.error is None, insight_result.error
    insight_uuid = insight_result.content_insight.insight_uuid
    proposal_result = _create_proposal(db_session, insight_uuid, baseline)
    assert proposal_result.error is None
    return baseline, insight_uuid, proposal_result


def test_enhancement_proposal_stays_draft_and_binds_exact(db_session):
    baseline, insight_uuid, result = _proposed_chain(db_session)
    proposal = result.enhancement_proposal
    assert proposal.status == "proposed"
    assert proposal.insight_uuid == insight_uuid
    assert proposal.baseline_content_version_uuid == baseline
    assert proposal.proposed_text == "Restructure the docs page body."


def test_enhancement_proposal_missing_insight_is_conflict(db_session):
    baseline = _seed_content_version(db_session)
    result = _create_proposal(db_session, "no-such-insight", baseline)
    assert result.error is not None
    assert result.error.code.name == "CONFLICT"


def test_enhancement_proposal_foreign_insight_rejected(db_session):
    baseline = _seed_content_version(db_session)
    foreign_observation = _record_seeded_observation(
        db_session, OTHER_PARTITION
    )
    db_session.commit()
    foreign_insight_result = _create_insight(
        geo_uuid=foreign_observation.observation_uuid,
        info=_info(OTHER_PARTITION),
    )
    assert foreign_insight_result.error is None
    foreign_uuid = foreign_insight_result.content_insight.insight_uuid
    result = _create_proposal(db_session, foreign_uuid, baseline)
    assert result.error is not None
    assert result.error.code.name == "TENANT_SCOPE_INVALID"


def test_acceptance_denies_agent_principals(db_session):
    _baseline, _insight, proposal = _proposed_chain(db_session)
    proposal_uuid = proposal.enhancement_proposal.proposal_uuid
    result = AcceptEnhancementProposal.mutate(
        None,
        _info(user_id="agent:runtime-1", roles=("agent",)),
        proposal_uuid=proposal_uuid,
    )
    assert result.error is not None
    assert result.error.code.name == "FORBIDDEN"
    db_session.rollback()
    assert (
        db_session.query(EnhancementProposalModel)
        .filter_by(proposal_uuid=proposal_uuid)
        .one()
        .status
        == "proposed"
    )


def test_acceptance_rejects_approved_by_argument(db_session):
    _baseline, _insight, proposal = _proposed_chain(db_session)
    result = AcceptEnhancementProposal.mutate(
        None,
        _info(),
        proposal_uuid=proposal.enhancement_proposal.proposal_uuid,
        approved_by="ap#someone",
    )
    assert result.error is not None
    assert result.error.code.name == "FORBIDDEN"


def test_acceptance_rejects_stale_revision(db_session):
    _baseline, _insight, proposal = _proposed_chain(db_session)
    result = AcceptEnhancementProposal.mutate(
        None,
        _info(),
        proposal_uuid=proposal.enhancement_proposal.proposal_uuid,
        expected_revision=7,
    )
    assert result.error is not None
    assert result.error.code.name == "STALE_SUBJECT"


def test_acceptance_rejects_changed_insight_baseline(db_session):
    _baseline, insight_uuid, proposal = _proposed_chain(db_session)
    new_baseline = _seed_content_version(db_session)
    insight_row = (
        db_session.query(ContentInsightModel)
        .filter_by(insight_uuid=insight_uuid)
        .one()
    )
    insight_row.baseline_content_version_uuid = new_baseline
    db_session.commit()
    result = AcceptEnhancementProposal.mutate(
        None,
        _info(),
        proposal_uuid=proposal.enhancement_proposal.proposal_uuid,
    )
    assert result.error is not None
    assert result.error.code.name == "STALE_SUBJECT"


def test_acceptance_creates_draft_and_no_version(db_session):
    baseline, _insight, proposal = _proposed_chain(db_session)
    result = AcceptEnhancementProposal.mutate(
        None,
        _info(),
        proposal_uuid=proposal.enhancement_proposal.proposal_uuid,
    )
    assert result.error is None, result.error
    assert result.enhancement_proposal.status == "accepted"
    accepted_uuid = result.enhancement_proposal.proposal_uuid
    version_row = (
        db_session.query(ContentVersionModel)
        .filter_by(version_uuid=baseline)
        .one()
    )
    assert result.content_document.document_uuid == version_row.document_uuid
    assert result.locale_content.content == {
        "body": "Restructure the docs page body."
    }
    # Acceptance publishes nothing and authorizes nothing: not one new
    # content version exists beyond the seeded baseline.
    versions = (
        db_session.query(ContentVersionModel)
        .filter_by(partition_key=PARTITION)
        .all()
    )
    assert len(versions) == 1
    assert versions[0].version_uuid == baseline
    assert (
        db_session.query(EnhancementProposalModel)
        .filter_by(proposal_uuid=accepted_uuid)
        .one()
        .status
        == "accepted"
    )


# ----------------------------------------------------------------------
# Provisioning mappings
# ----------------------------------------------------------------------

def test_github_repository_links_and_replays(db_session):
    _seed_site(db_session)
    first = LinkGithubRepository.mutate(
        None,
        _info(),
        site_uuid=SITE,
        repo_owner="acme",
        repo_name="site",
        mapping_notes={"authorized_by": "op#1"},
    )
    assert first.error is None, first.error
    assert first.replayed is False
    second = LinkGithubRepository.mutate(
        None,
        _info(),
        site_uuid=SITE,
        repo_owner="acme",
        repo_name="site",
    )
    assert second.error is None, second.error
    assert second.replayed is True
    assert (
        second.github_repository.repository_uuid
        == first.github_repository.repository_uuid
    )
    # A mapping is a record only: nothing was produced, deployed or
    # published anywhere.
    assert first.github_repository.status == "linked"


def test_domain_assignment_links_and_replays(db_session):
    _seed_site(db_session)
    first = AssignDomain.mutate(
        None,
        _info(),
        site_uuid=SITE,
        domain="docs.acme.example",
        provider="cloudflare",
        mapping_notes={"authorized_by": "op#1"},
    )
    assert first.error is None, first.error
    assert first.replayed is False
    second = AssignDomain.mutate(
        None,
        _info(),
        site_uuid=SITE,
        domain="docs.acme.example",
        provider="cloudflare",
    )
    assert second.error is None, second.error
    assert second.replayed is True
    assert (
        second.domain_assignment.assignment_uuid
        == first.domain_assignment.assignment_uuid
    )


# ----------------------------------------------------------------------
# Insight evidence join read (v0.8 contract surface)
# ----------------------------------------------------------------------

from website_management_engine.queries.improvement import (
    resolve_insight_evidence_for_insight,
)


def test_insight_evidence_for_insight_returns_joined_rows(db_session):
    """v0.8 read surface: every join row recorded at createContentInsight
    time is returned exactly as stored - kind + uuid, no aggregation,
    no inferred shape."""
    _seed_site(db_session)
    baseline = _seed_content_version(db_session)
    observation_a = _record_seeded_observation(db_session)
    observation_b = _record_seeded_observation(db_session)
    db_session.commit()
    snapshot_uuid = uuid4().hex
    result = _create_insight(
        geo_uuid=observation_a.observation_uuid,
        baseline_content_version_uuid=baseline,
    )
    assert result.error is None, result.error
    insight_uuid = result.content_insight.insight_uuid
    # The join table only records the evidence reference - the read
    # surface mirrors that exactly. Seeding extra join rows directly
    # covers both evidence_type kinds without dragging the full
    # MetricsSnapshot write path into a SQLite fixture.
    db_session.add(
        InsightEvidenceModel(
            partition_key=PARTITION,
            insight_uuid=insight_uuid,
            evidence_type="geo_observation",
            evidence_uuid=observation_b.observation_uuid,
        )
    )
    db_session.add(
        InsightEvidenceModel(
            partition_key=PARTITION,
            insight_uuid=insight_uuid,
            evidence_type="metrics_snapshot",
            evidence_uuid=snapshot_uuid,
        )
    )
    db_session.commit()

    rows = resolve_insight_evidence_for_insight(
        _info(), insight_uuid=insight_uuid
    )
    assert len(rows) == 3
    types_uuids = {(r.evidence_type, r.evidence_uuid) for r in rows}
    assert types_uuids == {
        ("geo_observation", observation_a.observation_uuid),
        ("geo_observation", observation_b.observation_uuid),
        ("metrics_snapshot", snapshot_uuid),
    }
    assert {r.evidence_type for r in rows} == {
        "geo_observation",
        "metrics_snapshot",
    }
    for row in rows:
        assert row.partition_key == PARTITION
        assert row.insight_uuid == insight_uuid


def test_insight_evidence_for_insight_returns_empty_when_unknown(db_session):
    """No insight with the given uuid in the active tenant scope - the
    resolver returns [] (RLS fails closed on the join table)."""
    _seed_site(db_session)
    assert (
        resolve_insight_evidence_for_insight(
            _info(), insight_uuid="no-such-insight"
        )
        == []
    )


def test_insight_evidence_for_insight_isolates_partition(db_session):
    """Cross-partition insightUuid returns no rows even when the same
    uuid exists in another tenant partition (RLS-equivalent guard at
    the SQL layer via partition_key filter on the join table)."""
    _seed_site(db_session)
    foreign_observation = _record_seeded_observation(
        db_session, OTHER_PARTITION
    )
    db_session.commit()
    foreign_insight = _create_insight(
        geo_uuid=foreign_observation.observation_uuid,
        info=_info(OTHER_PARTITION),
    )
    assert foreign_insight.error is None
    foreign_uuid = foreign_insight.content_insight.insight_uuid
    assert (
        db_session.query(InsightEvidenceModel)
        .filter_by(insight_uuid=foreign_uuid)
        .count()
        == 1
    )
    assert (
        resolve_insight_evidence_for_insight(
            _info(), insight_uuid=foreign_uuid
        )
        == []
    )
