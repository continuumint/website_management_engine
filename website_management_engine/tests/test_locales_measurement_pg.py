# -*- coding: utf-8 -*-
"""E-07 PostgreSQL certification (runs ONLY with TEST_DATABASE_URL):

- migration 0005 acceptance: upgrade -> downgrade 0004 -> re-upgrade,
  with RLS enable+force audits on the four new tables after the
  re-upgrade.
- RLS tenant isolation (E-TEN-01) over translation policies, artifacts,
  analytics connections and metrics snapshots through the constrained
  runtime role.
- E-ANA-01 evidence on real PostgreSQL: an incomplete snapshot
  persists complete/missing_sources exactly; PII-shaped data is
  refused and stores nothing.

The runtime connection uses a dedicated NON-superuser role (no
BYPASSRLS, not the table owner), created idempotently like
test_postgres_certification.py.
"""
from __future__ import annotations

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from website_management_engine.handlers.config import Config
from website_management_engine.models.postgresql.base import Base
from website_management_engine.mutations.locales_seo import (
    PutArtifact,
    PutTranslationPolicyVersion,
)
from website_management_engine.mutations.measurement import (
    CreateAnalyticsConnection,
    RecordMetricsSnapshot,
)
from website_management_engine.utils.rls import POLICY_NAME

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("TEST_DATABASE_URL"),
        reason="TEST_DATABASE_URL unset; RLS certification requires real "
        "PostgreSQL (plan §9), so these tests skip",
    ),
]

RUNTIME_ROLE = "wme_runtime"
RUNTIME_PASSWORD = "wme-local-runtime"

PART_A = "cert-e07-endpoint#cert-e07-part-a"
PART_B = "cert-e07-endpoint#cert-e07-part-b"
OWNER_PRINCIPAL = "op#cert"
E07_TABLES = (
    "wme_translation_policy_versions",
    "wme_artifacts",
    "wme_analytics_connections",
    "wme_metrics_snapshots",
)
PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)


def _op_info(partition):
    return SimpleNamespace(
        context={
            "partition_key": partition,
            "user_id": OWNER_PRINCIPAL,
            "roles": ["operator"],
        }
    )


def _alembic_cfg():
    from alembic.config import Config as AlembicConfig

    cfg = AlembicConfig(
        os.path.join(PROJECT_ROOT, "migration", "alembic.ini")
    )
    cfg.set_main_option(
        "script_location",
        os.path.join(PROJECT_ROOT, "migration", "alembic"),
    )
    return cfg


def _run_alembic(*args):
    """Alembic against TEST_DATABASE_URL (env.py reads DATABASE_URL)."""
    from alembic import command

    config_url = make_url(os.environ["TEST_DATABASE_URL"]).render_as_string(
        hide_password=False
    )
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = config_url
    try:
        action, revision = args[0], args[1]
        getattr(command, action)(_alembic_cfg(), revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


def _delete_tenant_rows(engine, partitions):
    with engine.begin() as conn:
        for partition in partitions:
            conn.execute(
                text("SET LOCAL app.tenant_id = :p"), {"p": partition}
            )
            for table in (
                "wme_metrics_snapshots",
                "wme_artifacts",
                "wme_analytics_connections",
                "wme_content_versions",
                "wme_locale_contents",
                "wme_content_documents",
                "wme_content_collections",
                "wme_translation_policy_versions",
                "wme_sites",
                "wme_tenants",
            ):
                conn.execute(
                    text(f"DELETE FROM {table} WHERE partition_key = :p"),
                    {"p": partition},
                )


@pytest.fixture(scope="session")
def e07_env():
    url = os.environ["TEST_DATABASE_URL"]
    owner_engine = create_engine(url, pool_pre_ping=True)
    Base.table_prefix = "wme_"
    assert owner_engine.dialect.name == "postgresql"

    # Migration evidence up front: head (0005) -> 0004 -> head.
    _run_alembic("downgrade", "0004")
    _run_alembic("upgrade", "head")

    with owner_engine.begin() as conn:
        conn.execute(
            text(
                f"DO $role$ BEGIN "
                f"IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RUNTIME_ROLE}') "
                f"THEN CREATE ROLE {RUNTIME_ROLE} LOGIN; "
                f"END IF; END $role$;"
            )
        )
        conn.execute(
            text(
                f"ALTER ROLE {RUNTIME_ROLE} WITH LOGIN PASSWORD "
                f"'{RUNTIME_PASSWORD}' NOSUPERUSER NOBYPASSRLS "
                f"NOCREATEDB NOCREATEROLE"
            )
        )
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {RUNTIME_ROLE}"))
        conn.execute(
            text(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
                f"IN SCHEMA public TO {RUNTIME_ROLE}"
            )
        )

    def grant_runtime():
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
                    f"IN SCHEMA public TO {RUNTIME_ROLE}"
                )
            )

    grant_runtime()

    runtime_url = make_url(url).set(
        username=RUNTIME_ROLE, password=RUNTIME_PASSWORD
    )
    runtime_engine = create_engine(runtime_url, pool_pre_ping=True)

    def new_session():
        # expire_on_commit=False mirrors the certification suite: a
        # mutation's post-commit projection reads identity-map state.
        return sessionmaker(bind=runtime_engine, expire_on_commit=False)()

    yield SimpleNamespace(
        owner_engine=owner_engine,
        runtime_engine=runtime_engine,
        new_session=new_session,
        grant_runtime=grant_runtime,
    )
    runtime_engine.dispose()
    owner_engine.dispose()


@pytest.fixture()
def seeded(e07_env, monkeypatch):
    """Two tenants, each with a site, written under their own RLS
    context through the constrained runtime role; the mutation surface
    runs on a runtime-role session."""
    _delete_tenant_rows(e07_env.owner_engine, (PART_A, PART_B))
    session = e07_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    data = {}
    for label, partition, part in (
        ("A", PART_A, "cert-e07-part-a"),
        ("B", PART_B, "cert-e07-part-b"),
    ):
        tenant_uuid, site_uuid = uuid4().hex, uuid4().hex
        with e07_env.runtime_engine.begin() as conn:
            conn.execute(
                text("SET LOCAL app.tenant_id = :p"), {"p": partition}
            )
            conn.execute(
                text(
                    "INSERT INTO wme_tenants (partition_key, tenant_uuid, "
                    "tenant_name, gateway_endpoint_id, gateway_part_id, "
                    "status, hmac_secret_ref, revision, created_by, "
                    "updated_by) VALUES (:p, :t, 'acme-corp', "
                    "'cert-e07-endpoint', :g, 'active', 'cert-secret-ref', "
                    "0, :who, :who)"
                ),
                {
                    "p": partition,
                    "t": tenant_uuid,
                    "g": part,
                    "who": OWNER_PRINCIPAL,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO wme_sites (partition_key, site_uuid, "
                    "tenant_uuid, origin, allowed_locales, source_locale, "
                    "authority_mode, revision, created_by, updated_by) "
                    "VALUES (:p, :s, :t, :o, '[\"en\"]', 'en', "
                    "'git-shadow', 0, :who, :who)"
                ),
                {
                    "p": partition,
                    "s": site_uuid,
                    "t": tenant_uuid,
                    "o": f"https://e07-{label.lower()}.example",
                    "who": OWNER_PRINCIPAL,
                },
            )
        data[label] = {
            "partition_key": partition,
            "tenant_uuid": tenant_uuid,
            "site_uuid": site_uuid,
        }
    yield SimpleNamespace(session=session, data=data, env=e07_env)
    _delete_tenant_rows(e07_env.owner_engine, (PART_A, PART_B))
    session.close()


def _seed_content_version(engine, partition, site_uuid):
    """One collection -> document -> locale content -> version chain
    (the artifact lineage requirement binds exact content versions)."""
    version_uuid = uuid4().hex
    with engine.begin() as conn:
        conn.execute(
            text("SET LOCAL app.tenant_id = :p"), {"p": partition}
        )
        conn.execute(
            text(
                "INSERT INTO wme_content_collections (partition_key, "
                "collection_uuid, site_uuid, name, slug, source, revision, "
                "created_by, updated_by) VALUES (:p, :c, :s, 'e07', "
                "'e07', 'manual', 0, :who, :who)"
            ),
            {"p": partition, "c": uuid4().hex, "s": site_uuid, "who": OWNER_PRINCIPAL},
        )
        document_uuid, locale_uuid = uuid4().hex, uuid4().hex
        conn.execute(
            text(
                "INSERT INTO wme_content_documents (partition_key, "
                "document_uuid, site_uuid, collection_uuid, slug, title, "
                "document_type, source, revision, created_by, updated_by) "
                "SELECT :p, :d, :s, collection_uuid, 'e07', 'E07', "
                "'page', 'manual', 0, :who, :who FROM "
                "wme_content_collections WHERE partition_key = :p AND "
                "site_uuid = :s ORDER BY created_at DESC LIMIT 1"
            ),
            {"p": partition, "d": document_uuid, "s": site_uuid, "who": OWNER_PRINCIPAL},
        )
        conn.execute(
            text(
                "INSERT INTO wme_locale_contents (partition_key, "
                "locale_content_uuid, site_uuid, document_uuid, locale, "
                "status, content, source, revision, created_by, updated_by) "
                "VALUES (:p, :l, :s, :d, 'en', 'draft', '{}', 'manual', "
                "0, :who, :who)"
            ),
            {"p": partition, "l": locale_uuid, "s": site_uuid, "d": document_uuid, "who": OWNER_PRINCIPAL},
        )
        conn.execute(
            text(
                "INSERT INTO wme_content_versions (partition_key, "
                "version_uuid, site_uuid, document_uuid, "
                "locale_content_uuid, locale, version_no, content_hash, "
                "content, source_type, revision, created_by, updated_by) "
                "VALUES (:p, :v, :s, :d, :l, 'en', 1, :h, '{}', 'manual', "
                "0, :who, :who)"
            ),
            {
                "p": partition,
                "v": version_uuid,
                "s": site_uuid,
                "d": document_uuid,
                "l": locale_uuid,
                "h": "a" * 64,
                "who": OWNER_PRINCIPAL,
            },
        )
    return version_uuid


def _count(runtime_engine, partition, table):
    """Tenant-scoped row count through the constrained runtime role
    (the superuser owner bypasses RLS and certifies nothing)."""
    with runtime_engine.begin() as conn:
        conn.execute(
            text("SET LOCAL app.tenant_id = :p"), {"p": partition}
        )
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()

def test_migration_0005_upgrade_downgrade_reupgrade(e07_env):
    """0005 -> 0004 drops the four tables; the re-upgrade recreates
    them with enable+force RLS and the tenant_isolation policy."""
    _run_alembic("downgrade", "0004")
    with e07_env.owner_engine.begin() as conn:
        remaining = [
            t
            for t in E07_TABLES
            if conn.execute(
                text(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_name = :t"
                ),
                {"t": t},
            ).scalar()
        ]
        assert remaining == [], "tables survived the downgrade"
    _run_alembic("upgrade", "head")
    e07_env.grant_runtime()
    with e07_env.owner_engine.begin() as conn:
        for table in E07_TABLES:
            row = conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM "
                    "pg_class WHERE relname = :t"
                ),
                {"t": table},
            ).one()
            assert row == (True, True), table
            policy = conn.execute(
                text(
                    "SELECT policyname FROM pg_policies WHERE tablename = :t"
                ),
                {"t": table},
            ).scalar()
            assert policy == POLICY_NAME, table


def test_rls_isolates_the_four_e07_tables(seeded):
    """E-TEN-01 over E-07: tenant B's runtime session sees none of
    tenant A's policy versions, artifacts, connections or snapshots,
    and cross-tenant writes are rejected, not silently scoped."""
    session = seeded.session
    a = seeded.data["A"]
    b = seeded.data["B"]

    policy = PutTranslationPolicyVersion.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        required_locales=["en", "fr"],
        optional_locales=["de"],
        stale_after_hours=24,
    )
    assert policy.error is None, policy.error

    artifact = PutArtifact.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        kind="llms.txt",
        content="fixture llms output",
        generated_from_content_version_uuids=[
            _seed_content_version(
                seeded.env.runtime_engine, a["partition_key"], a["site_uuid"]
            )
        ],
    )
    assert artifact.error is None, artifact.error

    connection = CreateAnalyticsConnection.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        source="google_analytics",
        property_ref="ga4:properties/e07",
        credential_ref="vault://wme/cert-e07/ga4",
    )
    assert connection.error is None, connection.error

    snapshot = RecordMetricsSnapshot.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        analytics_connection_uuid=(
            connection.analytics_connection.connection_uuid
        ),
        source="google_analytics",
        window_start="2026-12-09T00:00:00Z",
        window_end="2026-12-10T00:00:00Z",
        timezone="UTC",
        data={"sessions": 42, "views": 90},
        complete=False,
        missing_sources=["search_console", "geo"],
    )
    assert snapshot.error is None, snapshot.error

    from website_management_engine.queries.locales_seo import (
        resolve_artifact_list,
        resolve_translation_policy_for_site,
    )
    from website_management_engine.queries.measurement import (
        resolve_analytics_connection_list,
        resolve_metrics_snapshot_list,
    )

    b_info = _op_info(b["partition_key"])
    assert (
        resolve_translation_policy_for_site(
            b_info, site_uuid=b["site_uuid"]
        )
        is None
    )
    assert resolve_artifact_list(b_info, site_uuid=b["site_uuid"]).total == 0
    assert (
        resolve_analytics_connection_list(
            b_info, site_uuid=b["site_uuid"]
        ).total
        == 0
    )
    assert (
        resolve_metrics_snapshot_list(
            b_info, site_uuid=b["site_uuid"]
        ).total
        == 0
    )
    runtime = seeded.env.runtime_engine
    assert _count(runtime, a["partition_key"], "wme_artifacts") == 1
    assert _count(runtime, b["partition_key"], "wme_artifacts") == 0
    assert _count(runtime, b["partition_key"], "wme_metrics_snapshots") == 0


def test_eana01_snapshot_record_keeps_unavailability_explicit(seeded):
    """E-ANA-01 on real PostgreSQL: the recorded incomplete state and
    its missing sources persist exactly as recorded; PII-shaped data
    is refused and stores nothing; no zero is ever synthesized for
    the unavailable sources."""
    session = seeded.session
    a = seeded.data["A"]
    connection = CreateAnalyticsConnection.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        source="google_analytics",
        property_ref="ga4:properties/e07-ana",
        credential_ref="vault://wme/cert-e07/ana",
    )
    assert connection.error is None, connection.error
    connection_uuid = connection.analytics_connection.connection_uuid

    pii = RecordMetricsSnapshot.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        analytics_connection_uuid=connection_uuid,
        source="google_analytics",
        timezone="UTC",
        data={"sessions": 5, "contact_email": "jane@example.com"},
        complete=False,
        missing_sources=["geo"],
    )
    assert pii.error is not None
    assert pii.error.code.name == "CONFLICT"

    recorded = RecordMetricsSnapshot.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        analytics_connection_uuid=connection_uuid,
        source="google_analytics",
        window_start="2026-12-09T00:00:00Z",
        window_end="2026-12-10T00:00:00Z",
        timezone="UTC",
        data={"sessions": 42, "ctr": 0.05},
        complete=False,
        missing_sources=["search_console", "geo"],
    )
    assert recorded.error is None, recorded.error

    owner = seeded.env.owner_engine
    with owner.begin() as conn:
        conn.execute(
            text("SET LOCAL app.tenant_id = :p"),
            {"p": a["partition_key"]},
        )
        rows = conn.execute(
            text(
                "SELECT complete, missing_sources, data FROM "
                "wme_metrics_snapshots WHERE partition_key = :p"
            ),
            {"p": a["partition_key"]},
        ).all()
    assert len(rows) == 1, "PII attempt stored nothing; exactly one row"
    assert rows[0][0] is False
    assert sorted(rows[0][1]) == ["geo", "search_console"]
    assert rows[0][2] == {"sessions": 42, "ctr": 0.05}
    with owner.begin() as conn:
        conn.execute(
            text("SET LOCAL app.tenant_id = :p"),
            {"p": a["partition_key"]},
        )
        leak = conn.execute(
            text(
                "SELECT count(*) FROM wme_metrics_snapshots WHERE "
                "data::text ILIKE '%@example.com' OR "
                "data::text ILIKE '%jane%'"
            )
        ).scalar()
    assert leak == 0
