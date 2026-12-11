# -*- coding: utf-8 -*-
"""E-09 social PostgreSQL certification (runs ONLY with
TEST_DATABASE_URL):

- migration 0007 acceptance: downgrade 0006 -> upgrade head ->
  downgrade 0006 -> re-upgrade, with RLS enable+force audits on the
  five new tables after the run.
- RLS tenant isolation (E-TEN-01) over account mappings, drafts,
  versions, publications and observations through the constrained
  runtime role.
- the full social flow under the runtime role, including the
  E-SOC-01 partial-success scenario: two destinations claim
  independently, one lands and the other parks pending_reconciliation
  with verbatim evidence (E-OPS-01: never auto-failed), and a
  fenced retry of the parked publication conflicts.

The runtime connection uses a dedicated NON-superuser role (no
BYPASSRLS, not the table owner), created idempotently like
test_postgres_certification.py."""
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
from website_management_engine.mutations.record_content_decision import (
    RecordContentDecision,
)
from website_management_engine.mutations.request_content_review import (
    RequestContentReview,
)
from website_management_engine.mutations.social import (
    BeginSocialPublication,
    CreateSocialPostDraft,
    FreezeSocialPostVersion,
    LinkSocialAccount,
    RecordSocialPublicationObservation,
    ReconcileSocialPublication,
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

PART_A = "cert-e09-endpoint#cert-e09-part-a"
PART_B = "cert-e09-endpoint#cert-e09-part-b"
OWNER_PRINCIPAL = "op#cert"
E09_TABLES = (
    "wme_social_account_connections",
    "wme_social_post_drafts",
    "wme_social_post_versions",
    "wme_social_publications",
    "wme_social_publication_observations",
)
TENANT_TABLES = (
    "wme_social_publication_observations",
    "wme_social_publications",
    "wme_social_post_versions",
    "wme_social_post_drafts",
    "wme_social_account_connections",
    "wme_approval_decisions",
    "wme_decision_requests",
    "wme_state_transitions",
    "wme_outbox_events",
    "wme_human_actions",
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
def e09_env():
    url = os.environ["TEST_DATABASE_URL"]
    owner_engine = create_engine(url, pool_pre_ping=True)
    Base.table_prefix = "wme_"
    assert owner_engine.dialect.name == "postgresql"

    _run_alembic("downgrade", "0006")
    _run_alembic("upgrade", "head")
    _run_alembic("downgrade", "0006")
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
def seeded(e09_env, monkeypatch):
    """Two tenants, each with a site, written under their own RLS
    context through the constrained runtime role; the mutation surface
    runs on a runtime-role session."""
    _delete_tenant_rows(e09_env.owner_engine, (PART_A, PART_B))
    session = e09_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    data = {}
    for label, partition, part in (
        ("A", PART_A, "cert-e09-part-a"),
        ("B", PART_B, "cert-e09-part-b"),
    ):
        tenant_uuid, site_uuid = uuid4().hex, uuid4().hex
        with e09_env.runtime_engine.begin() as conn:
            conn.execute(
                text("SET LOCAL app.tenant_id = :p"), {"p": partition}
            )
            conn.execute(
                text(
                    "INSERT INTO wme_tenants (partition_key, tenant_uuid, "
                    "tenant_name, gateway_endpoint_id, gateway_part_id, "
                    "status, hmac_secret_ref, revision, created_by, "
                    "updated_by) VALUES (:p, :t, 'acme-corp', "
                    "'cert-e09-endpoint', :g, 'active', 'cert-secret-ref', "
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
                    "o": f"https://e09-{label.lower()}.example",
                    "who": OWNER_PRINCIPAL,
                },
            )
        data[label] = {
            "partition_key": partition,
            "tenant_uuid": tenant_uuid,
            "site_uuid": site_uuid,
        }
    yield SimpleNamespace(session=session, data=data, env=e09_env)
    session.rollback()
    session.close()
    _delete_tenant_rows(e09_env.owner_engine, (PART_A, PART_B))


def test_migration_0007_rls_acceptance(e09_env):
    with e09_env.owner_engine.connect() as conn:
        for table in E09_TABLES:
            row = conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = :n"
                ),
                {"n": table},
            ).first()
            assert row is not None, f"missing table {table}"
            assert row[0] and row[1], f"{table} not ENABLEd+FORCEd"
            policy = conn.execute(
                text(
                    "SELECT policyname FROM pg_policies "
                    "WHERE schemaname = current_schema() AND tablename = :n"
                ),
                {"n": table},
            ).first()
            assert policy is not None and policy[0] == POLICY_NAME


def _social_chain(seeded, label, platform="linkedin", account=None):
    """link account (person) -> agent draft -> freeze."""
    partition = seeded.data[label]["partition_key"]
    site_uuid = seeded.data[label]["site_uuid"]
    if account:
        linked = LinkSocialAccount.mutate(
            None,
            _op_info(partition),
            site_uuid=site_uuid,
            platform=platform,
            account_handle=account,
            credential_ref="gateway://social/e09",
        )
        assert linked.error is None, linked.error
    draft = CreateSocialPostDraft.mutate(
        None,
        _agent_info(partition),
        site_uuid=site_uuid,
        platform=platform,
        body=f"E09 launch {label}",
        media_refs=["media://e09.png"],
        link_metadata={"url": "https://e09.example"},
    )
    assert draft.error is None, draft.error
    frozen = FreezeSocialPostVersion.mutate(
        None,
        _agent_info(partition),
        draft_uuid=draft.social_post_draft.draft_uuid,
        expected_draft_revision=0,
    )
    assert frozen.error is None, frozen.error
    return draft, frozen.social_post_version


def _approve_destination(seeded, partition, version, destination):
    requested = RequestContentReview.mutate(
        None,
        _op_info(partition),
        subject_type="social_post_version",
        subject_uuid=version.version_uuid,
    )
    assert requested.error is None, requested.error
    decided = RecordContentDecision.mutate(
        None,
        _op_info(partition),
        request_uuid=requested.decision_request.request_uuid,
        action="approve",
        destination=destination,
        subject_hash=version.post_hash,
    )
    assert decided.error is None, decided.error


def test_rls_tenant_isolation_over_social_tables(seeded):
    for label, partition in (("A", PART_A), ("B", PART_B)):
        _, version = _social_chain(
            seeded, label, account=f"acme-{label.lower()}"
        )
        _approve_destination(seeded, partition, version, "linkedin")
        claim = BeginSocialPublication.mutate(
            None,
            _agent_info(partition),
            version_uuid=version.version_uuid,
            destination="linkedin",
            expected_post_hash=version.post_hash,
        )
        assert claim.error is None, claim.error
        observed = RecordSocialPublicationObservation.mutate(
            None,
            _agent_info(partition),
            publication_uuid=claim.social_publication.publication_uuid,
            fence_token=claim.social_publication.fence_token,
            result="posted",
            provider_refs=[f"urn:li:share:{label.lower()}"],
            observation={"url": f"https://linkedin.example/{label}"},
        )
        assert observed.error is None, observed.error
    with seeded.env.runtime_engine.begin() as conn:
        conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": PART_A})
        for table in E09_TABLES:
            rows = conn.execute(
                text(f"SELECT COUNT(*) FROM {table}")
            ).scalar()
            foreign = conn.execute(
                text(
                    f"SELECT COUNT(*) FROM {table} "
                    f"WHERE partition_key <> :p"
                ),
                {"p": PART_A},
            ).scalar()
            assert rows > 0, f"no rows visible in tenant A for {table}"
            assert foreign == 0, f"tenant A sees foreign rows in {table}"


def test_social_flow_and_e_soc_01_partial_success(seeded):
    data = seeded.data
    partition_a = data["A"]["partition_key"]
    _, version = _social_chain(seeded, "A", platform="linkedin")

    # Two destinations claim independently (E-SOC-01).
    for destination in ("linkedin:acme-primary", "linkedin:acme-secondary"):
        _approve_destination(seeded, partition_a, version, destination)
    first = BeginSocialPublication.mutate(
        None,
        _agent_info(partition_a),
        version_uuid=version.version_uuid,
        destination="linkedin:acme-primary",
        expected_post_hash=version.post_hash,
    )
    assert first.error is None, first.error
    second = BeginSocialPublication.mutate(
        None,
        _agent_info(partition_a),
        version_uuid=version.version_uuid,
        destination="linkedin:acme-secondary",
        expected_post_hash=version.post_hash,
    )
    assert second.error is None, second.error
    claim_a = first.social_publication
    claim_b = second.social_publication
    assert claim_a.publication_uuid != claim_b.publication_uuid
    assert claim_a.fence_token and claim_b.fence_token

    # Destination one lands.
    posted = RecordSocialPublicationObservation.mutate(
        None,
        _agent_info(partition_a),
        publication_uuid=claim_a.publication_uuid,
        fence_token=claim_a.fence_token,
        result="posted",
        provider_refs=["urn:li:share:e09-1"],
        observation={"url": "https://linkedin.example/e09-1"},
    )
    assert posted.error is None, posted.error
    assert posted.social_publication.status == "posted"

    # Destination two reports an unknown outcome and parks with
    # verbatim evidence; nothing auto-marks the write failed
    # (E-OPS-01).
    parked = RecordSocialPublicationObservation.mutate(
        None,
        _agent_info(partition_a),
        publication_uuid=claim_b.publication_uuid,
        fence_token=claim_b.fence_token,
        result="unknown",
        provider_refs=[],
        observation={"provider": "linkedin", "note": "timeout"},
    )
    assert parked.error is None, parked.error
    assert parked.social_publication.status == "pending_reconciliation"
    assert (
        parked.social_publication.observation_evidence
        == {"provider": "linkedin", "note": "timeout"}
    )
    assert parked.social_publication.outcome is None

    # A fenced retry of the parked publication conflicts.
    retry = RecordSocialPublicationObservation.mutate(
        None,
        _agent_info(partition_a),
        publication_uuid=claim_b.publication_uuid,
        fence_token=claim_b.fence_token,
        result="posted",
        provider_refs=["urn:li:share:e09-2"],
        observation={"provider": "linkedin", "attempt": 2},
    )
    assert retry.error is not None
    assert retry.error.code.name == "CONFLICT"

    # Reconciliation finds the missing post: the finding is recorded
    # but the state stays pending_reconciliation (plan §9).
    reconciled = ReconcileSocialPublication.mutate(
        None,
        _op_info(partition_a),
        publication_uuid=claim_b.publication_uuid,
        fence_token=claim_b.fence_token,
        finding="not-found",
        provider_refs=[],
        evidence={"searched": "provider console"},
    )
    assert reconciled.error is None, reconciled.error
    row = (
        seeded.session.query(
            __import__(
                "website_management_engine.models.postgresql.social_publication",
                fromlist=["SocialPublicationModel"],
            ).SocialPublicationModel
        )
        .filter_by(
            partition_key=PART_A, publication_uuid=claim_b.publication_uuid
        )
        .one()
    )
    assert row.status == "pending_reconciliation"
    assert row.outcome is None
    assert row.reconciliation["finding"] == "not-found"
    assert row.reconciliation["complete"] is False

    # The first destination's success did not conceal the second's
    # unresolved state.
    assert posted.social_publication.status == "posted"


def test_cross_partition_decision_is_not_visible(seeded):
    partition_a = seeded.data["A"]["partition_key"]
    _, version = _social_chain(seeded, "A")
    _approve_destination(seeded, partition_a, version, "linkedin")
    claim = BeginSocialPublication.mutate(
        None,
        _agent_info(partition_a),
        version_uuid=version.version_uuid,
        destination="linkedin",
        expected_post_hash=version.post_hash,
    )
    assert claim.error is None, claim.error
    # The other tenant's session cannot see or reuse the claim.
    foreign = RecordSocialPublicationObservation.mutate(
        None,
        _agent_info(PART_B),
        publication_uuid=claim.social_publication.publication_uuid,
        fence_token=claim.social_publication.fence_token,
        result="posted",
        provider_refs=["urn:li:share:x"],
        observation={"url": "x"},
    )
    assert foreign.error is not None
    assert foreign.error.code.name == "TENANT_SCOPE_INVALID"
