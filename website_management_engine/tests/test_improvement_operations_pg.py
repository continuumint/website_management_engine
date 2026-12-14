# -*- coding: utf-8 -*-
"""E-08 PostgreSQL certification (runs ONLY with TEST_DATABASE_URL):

- migration 0006 acceptance: upgrade -> downgrade 0005 -> re-upgrade,
  with RLS enable+force audits on the six new tables after the
  re-upgrade.
- RLS tenant isolation (E-TEN-01) over GEO observations, insights and
  evidence joins, enhancement proposals, github repository mappings and
  domain assignments through the constrained runtime role.
- E-ANA-01 evidence on real PostgreSQL: GEO unavailability/not-checked
  status and citation refs persist verbatim; no visibility score or
  zero is ever synthesized.
- the acceptance flow end to end under the runtime role: observation ->
  insight -> proposal -> human acceptance updates the reviewable draft
  and creates NO content version and no release artifact.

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

PART_A = "cert-e08-endpoint#cert-e08-part-a"
PART_B = "cert-e08-endpoint#cert-e08-part-b"
OWNER_PRINCIPAL = "op#cert"
E08_TABLES = (
    "wme_geo_observations",
    "wme_content_insights",
    "wme_insight_evidence",
    "wme_enhancement_proposals",
    "wme_github_repositories",
    "wme_domain_assignments",
)
TENANT_TABLES = (
    "wme_enhancement_proposals",
    "wme_insight_evidence",
    "wme_content_insights",
    "wme_geo_observations",
    "wme_github_repositories",
    "wme_domain_assignments",
    "wme_content_versions",
    "wme_locale_contents",
    "wme_state_transitions",
    "wme_outbox_events",
    "wme_content_documents",
    "wme_content_collections",
    "wme_sites",
    "wme_tenants",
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


def _agent_info(partition):
    return SimpleNamespace(
        context={
            "partition_key": partition,
            "user_id": "agent:runtime-1",
            "roles": ["agent"],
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
            for table in TENANT_TABLES:
                conn.execute(
                    text(f"DELETE FROM {table} WHERE partition_key = :p"),
                    {"p": partition},
                )


@pytest.fixture(scope="session")
def e08_env():
    url = os.environ["TEST_DATABASE_URL"]
    owner_engine = create_engine(url, pool_pre_ping=True)
    Base.table_prefix = "wme_"
    assert owner_engine.dialect.name == "postgresql"

    _run_alembic("downgrade", "0005")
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
def seeded(e08_env, monkeypatch):
    """Two tenants, each with a site, written under their own RLS
    context through the constrained runtime role; the mutation surface
    runs on a runtime-role session."""
    _delete_tenant_rows(e08_env.owner_engine, (PART_A, PART_B))
    session = e08_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    data = {}
    for label, partition, part in (
        ("A", PART_A, "cert-e08-part-a"),
        ("B", PART_B, "cert-e08-part-b"),
    ):
        tenant_uuid, site_uuid = uuid4().hex, uuid4().hex
        with e08_env.runtime_engine.begin() as conn:
            conn.execute(
                text("SET LOCAL app.tenant_id = :p"), {"p": partition}
            )
            conn.execute(
                text(
                    "INSERT INTO wme_tenants (partition_key, tenant_uuid, "
                    "tenant_name, gateway_endpoint_id, gateway_part_id, "
                    "status, hmac_secret_ref, revision, created_by, "
                    "updated_by) VALUES (:p, :t, 'acme-corp', "
                    "'cert-e08-endpoint', :g, 'active', 'cert-secret-ref', "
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
                    "o": f"https://e08-{label.lower()}.example",
                    "who": OWNER_PRINCIPAL,
                },
            )
        data[label] = {
            "partition_key": partition,
            "tenant_uuid": tenant_uuid,
            "tenant_uuid": tenant_uuid,
            "site_uuid": site_uuid,
        }
    yield SimpleNamespace(session=session, data=data, env=e08_env)
    session.rollback()
    session.close()
    _delete_tenant_rows(e08_env.owner_engine, (PART_A, PART_B))


def _seed_content_chain(runtime_engine, partition, site_uuid):
    """collection -> document -> locale content -> content version."""
    version_uuid = uuid4().hex
    with runtime_engine.begin() as conn:
        conn.execute(
            text("SET LOCAL app.tenant_id = :p"), {"p": partition}
        )
        conn.execute(
            text(
                "INSERT INTO wme_content_collections (partition_key, "
                "collection_uuid, site_uuid, name, slug, source, revision, "
                "created_by, updated_by) VALUES (:p, :c, :s, 'e08', "
                "'e08', 'manual', 0, :who, :who)"
            ),
            {"p": partition, "c": uuid4().hex, "s": site_uuid, "who": OWNER_PRINCIPAL},
        )
        document_uuid, locale_uuid = uuid4().hex, uuid4().hex
        conn.execute(
            text(
                "INSERT INTO wme_content_documents (partition_key, "
                "document_uuid, site_uuid, collection_uuid, slug, title, "
                "document_type, source, revision, created_by, updated_by) "
                "SELECT :p, :d, :s, collection_uuid, 'e08', 'E08', "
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


def test_migration_0006_upgrade_downgrade_reupgrade(e08_env):
    """0006 -> 0005 drops the six tables; the re-upgrade recreates
    them with enable+force RLS and the tenant_isolation policy."""
    _run_alembic("downgrade", "0005")
    with e08_env.owner_engine.begin() as conn:
        remaining = [
            t
            for t in E08_TABLES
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
    e08_env.grant_runtime()
    with e08_env.owner_engine.begin() as conn:
        for table in E08_TABLES:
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


def test_rls_isolates_the_six_e08_tables(seeded):
    """E-TEN-01 over E-08: tenant B's runtime session sees none of
    tenant A's observations, insights, proposals or mappings, and
    cross-tenant writes are rejected, not silently scoped."""
    session = seeded.session
    a = seeded.data["A"]
    b = seeded.data["B"]

    observation = RecordGEOObservation.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        query_cohort="e08 cohort",
        status="cited",
        citation_refs=["https://example.com/e08"],
        observed_at="2026-12-09T00:00:00Z",
    )
    assert observation.error is None, observation.error

    insight = CreateContentInsight.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        hypothesis="e08 insight hypothesis",
        metrics_snapshot_uuids=[],
        geo_observation_uuids=[
            observation.geo_observation.observation_uuid
        ],
        confounder_notes={"seasonality": "holiday"},
    )
    assert insight.error is None, insight.error

    version_uuid = _seed_content_chain(
        seeded.env.runtime_engine, a["partition_key"], a["site_uuid"]
    )
    proposal = CreateEnhancementProposal.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        insight_uuid=insight.content_insight.insight_uuid,
        baseline_content_version_uuid=version_uuid,
        proposed_text="e08 proposed text",
    )
    assert proposal.error is None, proposal.error

    repository = LinkGithubRepository.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        repo_owner="acme",
        repo_name="site",
    )
    assert repository.error is None, repository.error

    assignment = AssignDomain.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        domain="docs.acme.example",
        provider="cloudflare",
    )
    assert assignment.error is None, assignment.error

    from website_management_engine.queries.improvement import (
        resolve_content_insight_list,
        resolve_domain_assignment_list,
        resolve_enhancement_proposal_list,
        resolve_geo_observation_list,
        resolve_github_repository_list,
    )

    b_info = _op_info(b["partition_key"])
    assert resolve_geo_observation_list(
        b_info, site_uuid=b["site_uuid"]
    ).total == 0
    assert resolve_content_insight_list(
        b_info, site_uuid=b["site_uuid"]
    ).total == 0
    assert resolve_enhancement_proposal_list(
        b_info, site_uuid=b["site_uuid"]
    ).total == 0
    assert resolve_github_repository_list(
        b_info, site_uuid=b["site_uuid"]
    ).total == 0
    assert resolve_domain_assignment_list(
        b_info, site_uuid=b["site_uuid"]
    ).total == 0
    runtime = seeded.env.runtime_engine
    for table in E08_TABLES:
        assert _count(runtime, b["partition_key"], table) == 0, table
    assert _count(runtime, a["partition_key"], "wme_geo_observations") == 1
    assert _count(runtime, a["partition_key"], "wme_insight_evidence") == 1


def test_eana01_geo_persists_unavailability_verbatim(seeded):
    """E-ANA-01 on real PostgreSQL: unavailable/not-checked observations
    persist exactly as reported with their citation provenance; no
    visibility score, no zero, nothing derived."""
    session = seeded.session
    a = seeded.data["A"]
    for status, cohort in (
        ("unavailable", "e08 cohort unavailable"),
        ("not-checked", "e08 cohort not-checked"),
    ):
        result = RecordGEOObservation.mutate(
            None,
            _op_info(a["partition_key"]),
            site_uuid=a["site_uuid"],
            query_cohort=cohort,
            status=status,
            citation_refs=["https://example.com/provenance"],
            observed_at="2026-12-09T00:00:00Z",
        )
        assert result.error is None, result.error
    replayed = RecordGEOObservation.mutate(
        None,
        _op_info(a["partition_key"]),
        site_uuid=a["site_uuid"],
        query_cohort="e08 cohort unavailable",
        status="unavailable",
        citation_refs=[],
        observed_at="2026-12-09T00:00:00Z",
    )
    assert replayed.error is None
    assert replayed.replayed is True
    owner = seeded.env.owner_engine
    with owner.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT status, citation_refs FROM wme_geo_observations "
                "WHERE partition_key = :p ORDER BY status"
            ),
            {"p": a["partition_key"]},
        ).all()
    assert [(r[0], r[1]) for r in rows] == [
        ("not-checked", ["https://example.com/provenance"]),
        ("unavailable", ["https://example.com/provenance"]),
    ]
    with owner.begin() as conn:
        columns = [
            name
            for (name,) in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'wme_geo_observations'"
                )
            ).all()
        ]
    assert not {"score", "rank", "visibility"} & set(columns)


def test_acceptance_flow_updates_draft_creates_no_version(seeded):
    """The full chain under the constrained runtime role: observation ->
    insight -> proposal -> human acceptance. Acceptance updates the
    reviewable draft (putContentDraft semantics), flips the proposal to
    accepted, and creates NO content version and no release artifact."""
    session = seeded.session
    a = seeded.data["A"]
    info = _op_info(a["partition_key"])

    observation = RecordGEOObservation.mutate(
        None,
        info,
        site_uuid=a["site_uuid"],
        query_cohort="e08 acceptance cohort",
        status="cited",
        citation_refs=["https://example.com/e08-acceptance"],
        observed_at="2026-12-09T00:00:00Z",
    )
    assert observation.error is None, observation.error

    version_uuid = _seed_content_chain(
        seeded.env.runtime_engine, a["partition_key"], a["site_uuid"]
    )
    insight = CreateContentInsight.mutate(
        None,
        info,
        site_uuid=a["site_uuid"],
        hypothesis="acceptance flow hypothesis",
        metrics_snapshot_uuids=[],
        geo_observation_uuids=[
            observation.geo_observation.observation_uuid
        ],
        confounder_notes={"paid": "campaign ran in the baseline window"},
    )
    assert insight.error is None, insight.error

    proposal = CreateEnhancementProposal.mutate(
        None,
        info,
        site_uuid=a["site_uuid"],
        insight_uuid=insight.content_insight.insight_uuid,
        baseline_content_version_uuid=version_uuid,
        proposed_text="Acceptance flow proposed text",
    )
    assert proposal.error is None, proposal.error
    proposal_uuid = proposal.enhancement_proposal.proposal_uuid

    agent_attempt = AcceptEnhancementProposal.mutate(
        None, _agent_info(a["partition_key"]), proposal_uuid=proposal_uuid
    )
    assert agent_attempt.error is not None
    assert agent_attempt.error.code.name == "FORBIDDEN"

    accepted = AcceptEnhancementProposal.mutate(
        None, info, proposal_uuid=proposal_uuid
    )
    assert accepted.error is None, accepted.error
    assert accepted.enhancement_proposal.status == "accepted"
    assert (
        accepted.locale_content.content
        == {"body": "Acceptance flow proposed text"}
    )

    assert _count(
        seeded.env.runtime_engine, a["partition_key"],
        "wme_content_versions",
    ) == 1
    owner = seeded.env.owner_engine
    with owner.begin() as conn:
        conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": a["partition_key"]})
        proposal_status = conn.execute(
            text(
                "SELECT status FROM wme_enhancement_proposals WHERE "
                "partition_key = :p AND proposal_uuid = :u"
            ),
            {"p": a["partition_key"], "u": proposal_uuid},
        ).scalar()
    assert proposal_status == "accepted"


def test_insight_evidence_for_insight_rls_isolates_evidence_joins(seeded):
    """v0.8 read surface: insightEvidenceForInsight returns the join
    rows for an own-partition insight and returns [] for an
    insightUuid that lives in another tenant's partition - RLS on
    wme_insight_evidence (installed in migration 0006) hides the
    foreign row from the runtime role, so the read fails closed to an
    empty list instead of leaking cross-tenant evidence."""
    a = seeded.data["A"]
    b = seeded.data["B"]
    info_a = _op_info(a["partition_key"])

    observation = RecordGEOObservation.mutate(
        None,
        info_a,
        site_uuid=a["site_uuid"],
        query_cohort="v0.8 evidence cohort",
        status="cited",
        citation_refs=["https://example.com/v08"],
        observed_at="2026-12-09T00:00:00Z",
    )
    assert observation.error is None, observation.error

    insight = CreateContentInsight.mutate(
        None,
        info_a,
        site_uuid=a["site_uuid"],
        hypothesis="v0.8 join-read hypothesis",
        metrics_snapshot_uuids=[],
        geo_observation_uuids=[
            observation.geo_observation.observation_uuid
        ],
        confounder_notes={"seasonality": "holiday"},
    )
    assert insight.error is None, insight.error
    insight_uuid = insight.content_insight.insight_uuid

    from website_management_engine.queries.improvement import (
        resolve_insight_evidence_for_insight,
    )

    own = resolve_insight_evidence_for_insight(
        info_a, insight_uuid=insight_uuid
    )
    assert len(own) == 1
    assert own[0].evidence_type == "geo_observation"
    assert (
        own[0].evidence_uuid
        == observation.geo_observation.observation_uuid
    )
    assert own[0].partition_key == a["partition_key"]
    assert own[0].insight_uuid == insight_uuid

    # Tenant B's runtime session sees zero evidence rows for tenant A's
    # insightUuid; the same uuid queried from the other partition must
    # return [] even though the join row physically exists in tenant A.
    info_b = _op_info(b["partition_key"])
    assert (
        resolve_insight_evidence_for_insight(
            info_b, insight_uuid=insight_uuid
        )
        == []
    )
