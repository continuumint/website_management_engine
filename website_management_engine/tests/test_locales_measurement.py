# -*- coding: utf-8 -*-
"""E-07 locales/measurement unit tests (SQLite-backed logic only; RLS
certification and migration acceptance live in
test_locales_measurement_pg.py).

Covers: translation policy current-pointer CAS (STALE_SUBJECT on a
changed subject), required/optional locale validation, artifact
deterministic dedupe + provenance validation, credential-reference
guard (secret-shaped values -> CONFLICT, nothing stored), PII-shaped
metrics keys/values -> CONFLICT with nothing stored, and the E-ANA-01
contract: incomplete snapshots persist complete/missing_sources
exactly and never synthesize values for unavailable sources."""
from __future__ import annotations

import datetime
import re
from types import SimpleNamespace
from uuid import uuid4

import pytest

from website_management_engine.models.postgresql import (
    AnalyticsConnectionModel,
    ArtifactModel,
    ContentVersionModel,
    MetricsSnapshotModel,
    TenantModel,
    SiteModel,
    TranslationPolicyVersionModel,
)
from website_management_engine.mutations.locales_seo import (
    PutArtifact,
    PutTranslationPolicyVersion,
)
from website_management_engine.mutations.measurement import (
    CreateAnalyticsConnection,
    RecordMetricsSnapshot,
)
from website_management_engine.queries.locales_seo import (
    resolve_translation_policy_for_site,
)

pytestmark = pytest.mark.unit

PARTITION = "ep1#part1"
SITE = "site1"
BAD_TOKEN = "abcdefghijklmnopqrstuvwxyz0123456789"


def _info(roles=("operator",), user_id="op#1"):
    return SimpleNamespace(
        context={
            "partition_key": PARTITION,
            "user_id": user_id,
            "roles": list(roles),
        }
    )


def _seed_site(db_session, site_uuid=SITE):
    existing = (
        db_session.query(TenantModel)
        .filter_by(partition_key=PARTITION)
        .first()
    )
    if existing is None:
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


def _seed_content_version(db_session, site_uuid=SITE):
    version_uuid = uuid4().hex
    db_session.add(
        ContentVersionModel(
            partition_key=PARTITION,
            version_uuid=version_uuid,
            site_uuid=site_uuid,
            document_uuid=uuid4().hex,
            locale_content_uuid=uuid4().hex,
            locale="en",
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


def _put_policy(info=None, **overrides):
    args = {
        "site_uuid": SITE,
        "required_locales": ["en", "fr"],
        "optional_locales": ["de"],
        "stale_after_hours": 24,
    }
    args.update(overrides)
    return PutTranslationPolicyVersion.mutate(None, info or _info(), **args)


def _err_code(result):
    assert result.error is not None, "expected a structured error payload"
    return getattr(result.error.code, "name", str(result.error.code))


def test_put_policy_creates_current_pointer(db_session):
    _seed_site(db_session)
    result = _put_policy()
    assert result.error is None, result.error
    policy = result.translation_policy_version
    assert policy.version == 1
    assert policy.status == "current"
    assert list(policy.required_locales) == ["en", "fr"]
    assert list(policy.optional_locales) == ["de"]
    assert policy.required_locale_count == 2
    assert policy.optional_locale_count == 1
    assert policy.has_required_locales is True
    read = resolve_translation_policy_for_site(
        SimpleNamespace(context={"partition_key": PARTITION}),
        site_uuid=SITE,
    )
    assert read.policy_uuid == policy.policy_uuid
    assert read.version == 1


def test_put_policy_cas_rejects_stale_pointer(db_session):
    _seed_site(db_session)
    first = _put_policy()
    assert first.error is None
    stale = _put_policy(expected_revision=99)
    assert _err_code(stale) == "STALE_SUBJECT"
    assert (
        db_session.query(TranslationPolicyVersionModel)
        .filter_by(partition_key=PARTITION)
        .count()
        == 1
    )
    follow_up = _put_policy(
        required_locales=["en"],
        optional_locales=["fr", "de"],
        expected_revision=first.translation_policy_version.revision,
    )
    assert follow_up.error is None, follow_up.error
    assert follow_up.translation_policy_version.version == 2
    superseded = (
        db_session.query(TranslationPolicyVersionModel)
        .filter_by(partition_key=PARTITION, version=1)
        .one()
    )
    assert superseded.status == "superseded"
    assert superseded.superseded_by_uuid == (
        follow_up.translation_policy_version.policy_uuid
    )


def test_put_policy_requires_live_pointer_for_expected_revision(db_session):
    _seed_site(db_session)
    result = _put_policy(expected_revision=1)
    assert _err_code(result) == "STALE_SUBJECT"
    assert (
        db_session.query(TranslationPolicyVersionModel).count() == 0
    )


def test_put_policy_validates_locale_sets(db_session):
    _seed_site(db_session)
    overlap = _put_policy(
        required_locales=["en"], optional_locales=["en", "fr"]
    )
    assert _err_code(overlap) == "CONFLICT"
    empty = _put_policy(required_locales=[], optional_locales=["de"])
    assert _err_code(empty) == "CONFLICT"
    assert (
        db_session.query(TranslationPolicyVersionModel).count() == 0
    )


def test_put_artifact_dedupes_deterministically(db_session):
    _seed_site(db_session)
    version_uuid = _seed_content_version(db_session)
    content = "https://site1.example/\n"

    def _put(artifact_content=content):
        return PutArtifact.mutate(
            None,
            _info(),
            site_uuid=SITE,
            kind="sitemap",
            content=artifact_content,
            generated_from_content_version_uuids=[version_uuid],
        )

    first = _put()
    assert first.error is None, first.error
    assert first.replayed is False
    artifact = first.artifact
    assert artifact.content_hash and len(artifact.content_hash) == 64
    assert list(artifact.generated_from_content_version_uuids) == [
        version_uuid
    ]
    replay = _put()
    assert replay.error is None
    assert replay.replayed is True
    assert replay.artifact.artifact_uuid == artifact.artifact_uuid
    assert (
        db_session.query(ArtifactModel)
        .filter_by(partition_key=PARTITION)
        .count()
        == 1
    )
    edited = _put(content + "https://site1.example/about\n")
    assert edited.error is None
    assert edited.replayed is False
    assert (
        db_session.query(ArtifactModel)
        .filter_by(partition_key=PARTITION)
        .count()
        == 2
    )


def test_put_artifact_validates_kind_and_lineage(db_session):
    _seed_site(db_session)
    version_uuid = _seed_content_version(db_session)
    bad_kind = PutArtifact.mutate(
        None,
        _info(),
        site_uuid=SITE,
        kind="newsletter",
        content="x",
        generated_from_content_version_uuids=[version_uuid],
    )
    assert _err_code(bad_kind) == "CONFLICT"
    orphan = PutArtifact.mutate(
        None,
        _info(),
        site_uuid=SITE,
        kind="hreflang",
        content="x",
        generated_from_content_version_uuids=[uuid4().hex],
    )
    assert _err_code(orphan) == "TENANT_SCOPE_INVALID"
    no_provenance = PutArtifact.mutate(
        None,
        _info(),
        site_uuid=SITE,
        kind="hreflang",
        content="x",
        generated_from_content_version_uuids=[],
    )
    assert _err_code(no_provenance) == "CONFLICT"
    unknown_policy = PutArtifact.mutate(
        None,
        _info(),
        site_uuid=SITE,
        kind="llms.txt",
        content="x",
        generated_from_policy_uuid=uuid4().hex,
        generated_from_content_version_uuids=[version_uuid],
    )
    assert _err_code(unknown_policy) == "TENANT_SCOPE_INVALID"
    assert db_session.query(ArtifactModel).count() == 0


def _create_connection(info=None, site_uuid=SITE, **overrides):
    args = {
        "site_uuid": site_uuid,
        "source": "google_analytics",
        "property_ref": "ga4:properties/123456",
        "credential_ref": "vault://wme/tenants/main/ga4",
        "duplicate_window_hours": 24,
    }
    args.update(overrides)
    return CreateAnalyticsConnection.mutate(None, info or _info(), **args)


def test_create_analytics_connection_replays_duplicate_property(db_session):
    _seed_site(db_session)
    first = _create_connection()
    assert first.error is None, first.error
    assert first.replayed is False
    assert first.analytics_connection.credential_ref.startswith("vault://")
    duplicate = _create_connection()
    assert duplicate.error is None
    assert duplicate.replayed is True
    assert (
        duplicate.analytics_connection.connection_uuid
        == first.analytics_connection.connection_uuid
    )
    assert (
        db_session.query(AnalyticsConnectionModel).count() == 1
    )


def test_create_analytics_connection_rejects_secret_shaped_credential(
    db_session,
):
    _seed_site(db_session)
    for ref in (
        f"sk-{BAD_TOKEN}",
        f"-----BEGIN {'PRIVATE KEY'}-----",
        BAD_TOKEN,
        f"AKIA{BAD_TOKEN[:16].upper()}",
        f"ghp_{BAD_TOKEN}{BAD_TOKEN[:12]}",
        "some inline secret with spaces",
    ):
        result = _create_connection(credential_ref=ref)
        assert _err_code(result) == "CONFLICT", ref
    assert db_session.query(AnalyticsConnectionModel).count() == 0


def _make_connection(db_session):
    result = _create_connection()
    assert result.error is None, result.error
    return result.analytics_connection


def _record(info=None, connection_uuid=None, **overrides):
    args = {
        "site_uuid": SITE,
        "analytics_connection_uuid": connection_uuid,
        "source": "google_analytics",
        "window_start": datetime.datetime(
            2026, 12, 9, tzinfo=datetime.timezone.utc
        ),
        "window_end": datetime.datetime(
            2026, 12, 10, tzinfo=datetime.timezone.utc
        ),
        "timezone": "UTC",
        "data": {"sessions": 120, "views": 300},
        "complete": False,
        "missing_sources": ["search_console", "geo"],
    }
    args.update(overrides)
    return RecordMetricsSnapshot.mutate(None, info or _info(), **args)


def _snapshots(db_session):
    return db_session.query(MetricsSnapshotModel).filter_by(
        partition_key=PARTITION
    )


def test_record_snapshot_persists_unavailable_sources_exactly(db_session):
    _seed_site(db_session)
    connection = _make_connection(db_session)
    result = _record(connection_uuid=connection.connection_uuid)
    assert result.error is None, result.error
    row = _snapshots(db_session).one()
    assert row.complete is False
    # Unavailable sources stay explicit, exactly as recorded: no
    # backfilled values of any kind (E-ANA-01).
    assert list(row.missing_sources) == ["search_console", "geo"]
    assert row.data == {"sessions": 120, "views": 300}
    assert row.analytics_connection_uuid == connection.connection_uuid


def test_record_snapshot_requires_coherent_completeness(db_session):
    _seed_site(db_session)
    connection = _make_connection(db_session)
    contradictory = _record(
        connection_uuid=connection.connection_uuid,
        complete=True,
        missing_sources=["geo"],
    )
    assert _err_code(contradictory) == "CONFLICT"
    unspecified = _record(
        connection_uuid=connection.connection_uuid,
        complete=False,
        missing_sources=[],
    )
    assert _err_code(unspecified) == "CONFLICT"
    assert _snapshots(db_session).count() == 0


def test_record_snapshot_rejects_pii_and_stores_nothing(db_session):
    _seed_site(db_session)
    connection = _make_connection(db_session)
    pii_variants = [
        {"sessions": 5, "email": "jane@example.com"},
        {"name": "Jane Doe", "sessions": 5},
        {"lead": {"passphrase": "hunter2"}},
        {"notes": "customer jane@example.com asked about pricing"},
        {"transcript": "visitor said something"},
        {"contact_phone": "+15551234567"},
    ]
    for data in pii_variants:
        result = _record(
            connection_uuid=connection.connection_uuid, data=data
        )
        assert _err_code(result) == "CONFLICT", data
        assert "PII-shaped" in result.error.message
    assert _snapshots(db_session).count() == 0


def test_record_snapshot_replays_identical_call(db_session):
    _seed_site(db_session)
    connection = _make_connection(db_session)
    first = _record(connection_uuid=connection.connection_uuid)
    assert first.error is None
    replay = _record(connection_uuid=connection.connection_uuid)
    assert replay.error is None
    assert replay.replayed is True
    assert (
        replay.metrics_snapshot.snapshot_uuid
        == first.metrics_snapshot.snapshot_uuid
    )
    next_window = _record(
        connection_uuid=connection.connection_uuid,
        window_start=datetime.datetime(
            2026, 12, 10, tzinfo=datetime.timezone.utc
        ),
        window_end=datetime.datetime(
            2026, 12, 11, tzinfo=datetime.timezone.utc
        ),
    )
    assert next_window.error is None
    assert next_window.replayed is False
    assert (
        next_window.metrics_snapshot.snapshot_uuid
        != first.metrics_snapshot.snapshot_uuid
    )
    assert _snapshots(db_session).count() == 2


def test_record_snapshot_binds_authorized_property_source(db_session):
    _seed_site(db_session, "site1")
    _seed_site(db_session, "site2")
    connection = _make_connection(db_session)
    wrong_source = _record(
        connection_uuid=connection.connection_uuid,
        source="search_console",
    )
    assert _err_code(wrong_source) == "FORBIDDEN"
    wrong_connection = _record(
        connection_uuid=uuid4().hex,
    )
    assert _err_code(wrong_connection) == "TENANT_SCOPE_INVALID"
    other_site = _create_connection(
        site_uuid="site2", credential_ref="vault://wme/tenants/alt/ga4"
    )
    cross_site = _record(
        connection_uuid=other_site.analytics_connection.connection_uuid
    )
    assert _err_code(cross_site) == "FORBIDDEN"
    assert _snapshots(db_session).count() == 0
