# -*- coding: utf-8 -*-
"""PostgreSQL certification: migration acceptance + RLS tenant isolation.

Covers the plan §9 validation IDs E-TEN-01, E-AUTH-01, E-PII-01 and
the engine-side E-LEAD-01 same-key concurrency contract, against a
real PostgreSQL instance:

- E-TEN-01: foreign-tenant UUIDs, cross-tenant joins, pagination
  beyond tenant scope, a pooled-connection reuse sequence (SET LOCAL
  must not leak tenant A's scope to tenant B, including an aborted
  transaction), a policy audit over every RLS table, and a simulated
  job-claim row touched under tenant B's context while tenant A
  claims.
- E-AUTH-01: forged actor context, agent principal at a human
  decision surface, stale CAS revision, wrong destination, and a
  submission_key reuse with a changed confirmed payload (CONFLICT).
- E-LEAD-01 (engine-side): OS-thread concurrent same-key prepare
  converges on exactly one handoff row.
- E-PII-01: no contact-like columns exist, and nothing contact-like
  is stored anywhere after a handoff is prepared with contact-laden
  input.

These tests run ONLY when ``TEST_DATABASE_URL`` points at a real
PostgreSQL instance; without it they skip rather than fail, because
RLS and concurrent-write semantics cannot be certified on SQLite
(plan §9).

The runtime connection uses a dedicated NON-superuser role (no
BYPASSRLS, not the table owner) created by the session fixture;
superuser connections bypass RLS and cannot certify isolation. The
migration chain (``alembic upgrade head``) must already be applied to
the database the URL names; the runtime role and its grants are
created idempotently here.
"""
from __future__ import annotations

import concurrent.futures
import datetime
import hashlib
import os
import re
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from website_management_engine.handlers.config import Config
from website_management_engine.models.postgresql import (  # noqa: F401
    AssistantConfigVersionModel,
    AssistantSessionModel,
    LeadHandoffModel,
    MarketingConnectionModel,
    MonitoringEventModel,
    OperationAttemptModel,
    OutboxEventModel,
    SiteModel,
    StateTransitionModel,
    TenantModel,
)
from website_management_engine.models.postgresql.base import Base
from website_management_engine.models.repositories import get_repo
from website_management_engine.mutations.create_tenant import CreateTenant
from website_management_engine.mutations.lead_handoff import (
    PrepareLeadHandoff,
    RecordLeadHandoffOutcome,
)
from website_management_engine.mutations.put_assistant_config_version import (
    PutAssistantConfigVersion,
)
from website_management_engine.utils.rls import (
    POLICY_NAME,
    _RLS_TABLES,
    set_rls_context,
    verify_rls_policies,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("TEST_DATABASE_URL"),
        reason="TEST_DATABASE_URL unset; RLS certification requires real "
        "PostgreSQL (plan §9), so these tests skip",
    ),
]

RUNTIME_ROLE = "wme_runtime"
RUNTIME_PASSWORD = "wme-local-runtime"  # throwaway local container value

PART_A = "cert-endpoint#cert-part-a"
PART_B = "cert-endpoint#cert-part-b"
OWNER_PRINCIPAL = "op#cert"
HMAC_KEY = b"cert-tenant-hmac-key"
VISITOR_TOKEN = "visitor-token"
CONSENT_VERSION = "consent-v1"


def _actor_context(partition, user_id=OWNER_PRINCIPAL, roles=("operator",), **extra):
    context = {"partition_key": partition, "user_id": user_id, "roles": list(roles)}
    context.update(extra)
    return context


@pytest.fixture(scope="session")
def cert_env():
    url = os.environ["TEST_DATABASE_URL"]
    owner_engine = create_engine(url, pool_pre_ping=True)
    Base.table_prefix = "wme_"
    assert owner_engine.dialect.name == "postgresql"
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
        conn.execute(
            text(
                f"ALTER ROLE {RUNTIME_ROLE} NOSUPERUSER NOBYPASSRLS "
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
        conn.execute(
            text(
                "TRUNCATE TABLE wme_state_transitions, wme_outbox_events, "
                "wme_monitoring_events, wme_operation_attempts, wme_lead_handoffs, "
                "wme_assistant_sessions, wme_assistant_config_versions, "
                "wme_marketing_connections, wme_sites, wme_tenants "
                "RESTART IDENTITY CASCADE"
            )
        )
    runtime_url = make_url(url).set(
        username=RUNTIME_ROLE, password=RUNTIME_PASSWORD
    )
    runtime_engine = create_engine(runtime_url, pool_pre_ping=True)

    def new_session():
        # expire_on_commit=False so a frozen mutation's post-commit
        # get_type() projection reads identity-map state instead of
        # opening a fresh (context-less) transaction.
        return sessionmaker(bind=runtime_engine, expire_on_commit=False)()

    yield SimpleNamespace(
        owner_engine=owner_engine,
        runtime_engine=runtime_engine,
        runtime_url=runtime_url.render_as_string(hide_password=True),
        new_session=new_session,
    )
    runtime_engine.dispose()
    owner_engine.dispose()


@contextmanager
def tenant_scope(env, partition):
    """One pooled connection, one transaction, RLS context = partition.

    Committed on clean exit, rolled back on error; the SET LOCAL
    context dies with the transaction either way.
    """
    conn = env.runtime_engine.connect()
    txn = conn.begin()
    try:
        if partition is not None:
            conn.execute(
                text("SET LOCAL app.tenant_id = :p"), {"p": partition}
            )
        yield conn
        txn.commit()
    except BaseException:
        txn.rollback()
        raise
    finally:
        conn.close()


def _scalar(conn, statement, params=None):
    return conn.execute(text(statement), params or {}).scalar()


def _rows(conn, statement, params=None):
    return conn.execute(text(statement), params or {}).fetchall()


@pytest.fixture(scope="session")
def seeded(cert_env):
    """Two tenants (A, B), each with a site, an approved config
    version, an active session, an active marketing connection and one
    Prepared handoff; every insert runs under its own tenant's RLS
    context through the constrained runtime role."""
    data = {}
    for label, partition, part in (
        ("A", PART_A, "cert-part-a"),
        ("B", PART_B, "cert-part-b"),
    ):
        tenant_uuid, site_uuid, cv_uuid = uuid4().hex, uuid4().hex, uuid4().hex
        session_uuid, connection_uuid, handoff_uuid = uuid4().hex, uuid4().hex, uuid4().hex
        with tenant_scope(cert_env, partition) as conn:
            conn.execute(
                text(
                    "INSERT INTO wme_tenants (partition_key, tenant_uuid, "
                    "tenant_name, gateway_endpoint_id, gateway_part_id, status, "
                    "hmac_secret_ref, revision, created_by, updated_by) "
                    "VALUES (:p, :t, 'acme-corp', 'cert-endpoint', :g, 'active', "
                    "'cert-secret-ref', 0, :who, :who)"
                ),
                {"p": partition, "t": tenant_uuid, "g": part, "who": OWNER_PRINCIPAL},
            )
            conn.execute(
                text(
                    "INSERT INTO wme_sites (partition_key, site_uuid, tenant_uuid, "
                    "origin, allowed_locales, source_locale, authority_mode, "
                    "active_config_version_uuid, revision, created_by, updated_by) "
                    "VALUES (:p, :s, :t, :o, '[\"en\"]', 'en', 'git-shadow', :c, "
                    "0, :who, :who)"
                ),
                {
                    "p": partition,
                    "s": site_uuid,
                    "t": tenant_uuid,
                    "o": f"https://tenant-{label.lower()}.example",
                    "c": cv_uuid,
                    "who": OWNER_PRINCIPAL,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO wme_assistant_config_versions "
                    "(partition_key, config_version_uuid, site_uuid, version_no, "
                    "status, knowledge_scope, allowed_lead_fields, allowed_tools, "
                    "disclosure, consent_policy_version, model_provider, model_name, "
                    "model_terms_version, session_expiry_policy, revision, "
                    "created_by, updated_by) "
                    "VALUES (:p, :c, :s, 1, 'approved', '{}', '[]', '[]', '{}', "
                    ":consent, 'fixture-provider', 'fixture-model', 'terms-v1', "
                    "'{\"session_ttl_seconds\": 3600}', 0, :who, :who)"
                ),
                {
                    "p": partition,
                    "c": cv_uuid,
                    "s": site_uuid,
                    "consent": CONSENT_VERSION,
                    "who": OWNER_PRINCIPAL,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO wme_assistant_sessions "
                    "(partition_key, session_uuid, site_uuid, config_version_uuid, "
                    "token_hash, owner_principal, status, expires_at, "
                    "bounded_task_refs, revision, created_by, updated_by) "
                    "VALUES (:p, :sess, :s, :c, :th, :owner, 'active', "
                    "now() + interval '1 hour', '{}', 0, :who, :who)"
                ),
                {
                    "p": partition,
                    "sess": session_uuid,
                    "s": site_uuid,
                    "c": cv_uuid,
                    "th": hashlib.sha256(VISITOR_TOKEN.encode()).hexdigest(),
                    "owner": OWNER_PRINCIPAL,
                    "who": OWNER_PRINCIPAL,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO wme_marketing_connections "
                    "(partition_key, connection_uuid, site_uuid, mapped_endpoint, "
                    "mapped_partition, contract_version, allowed_operations, "
                    "readiness_evidence, status, revision, created_by, updated_by) "
                    "VALUES (:p, :m, :s, :e, :p, 'v1', "
                    "'[\"prepareLeadHandoff\"]', '{}', 'active', 0, :who, :who)"
                ),
                {
                    "p": partition,
                    "m": connection_uuid,
                    "s": site_uuid,
                    "e": f"https://marketing-{label.lower()}.local",
                    "who": OWNER_PRINCIPAL,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO wme_lead_handoffs "
                    "(partition_key, handoff_uuid, session_uuid, site_uuid, "
                    "marketing_connection_uuid, submission_key, "
                    "confirmed_payload_hmac, consent_policy_version, "
                    "recovery_state, revision, created_by, updated_by) "
                    "VALUES (:p, :h, :sess, :s, :m, :key, :hmac, :consent, "
                    "'Prepared', 0, :who, :who)"
                ),
                {
                    "p": partition,
                    "h": handoff_uuid,
                    "sess": session_uuid,
                    "s": site_uuid,
                    "m": connection_uuid,
                    "key": f"seed-submission-{label}",
                    "hmac": "f" * 64,
                    "consent": CONSENT_VERSION,
                    "who": OWNER_PRINCIPAL,
                },
            )
        data[label] = {
            "partition": partition,
            "tenant_uuid": tenant_uuid,
            "site_uuid": site_uuid,
            "config_version_uuid": cv_uuid,
            "session_uuid": session_uuid,
            "connection_uuid": connection_uuid,
            "handoff_uuid": handoff_uuid,
        }
    return data


@pytest.fixture()
def mutation_env(cert_env, monkeypatch):
    """Point the frozen mutations at a real PG session under the
    constrained runtime role, with a fixed tenant secret resolver."""
    session = cert_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    monkeypatch.setattr(
        Config, "SECRET_RESOLVER", lambda ref: HMAC_KEY, raising=False
    )
    yield SimpleNamespace(session=session, env=cert_env)
    session.close()


def run_mutation(mutation_env, partition, mutation_cls, **kwargs):
    """Run one frozen mutation against PG; SET LOCAL immediately before
    means the whole mutation (reads through its internal commit) lives
    in one transaction under the tenant's RLS context."""
    session = mutation_env.session
    set_rls_context(session, partition)
    info = SimpleNamespace(context=_actor_context(partition))
    return mutation_cls.mutate(None, info, **kwargs)


def error_code(result):
    assert result.error is not None, "expected a structured error payload"
    return getattr(result.error.code, "name", str(result.error.code))


def rls_tables():
    return sorted(Base.metadata.tables)


# ---------------------------------------------------------------------------
# Policy audit (E-TEN-01 precondition)
# ---------------------------------------------------------------------------


def test_runtime_role_has_no_privilege_escalation(cert_env):
    with cert_env.runtime_engine.connect() as conn:
        attrs = _rows(
            conn,
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = :r",
            {"r": RUNTIME_ROLE},
        )
        assert attrs[0] == (False, False), attrs


def test_every_rls_table_enabled_forced_with_partition_policy(cert_env):
    with cert_env.owner_engine.connect() as conn:
        for table_name in _RLS_TABLES:
            full = f"wme_{table_name}"
            row = _rows(
                conn,
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = :n AND relnamespace = "
                "(SELECT oid FROM pg_namespace WHERE nspname = 'public')",
                {"n": full},
            )
            assert row == [(True, True)], full
            policy = _rows(
                conn,
                "SELECT policyname FROM pg_policies "
                "WHERE schemaname = 'public' AND tablename = :n "
                "AND policyname = :pn",
                {"n": full, "pn": POLICY_NAME},
            )
            assert policy, f"{full} missing {POLICY_NAME}"


def test_utils_rls_audit_passes_under_runtime_role(cert_env):
    verify_rls_policies(cert_env.runtime_engine)


# ---------------------------------------------------------------------------
# E-TEN-01: isolation scenarios
# ---------------------------------------------------------------------------


def test_foreign_tenant_ids_and_joins_disclose_nothing(cert_env, seeded):
    for label, other in (("A", "B"), ("B", "A")):
        mine, theirs = seeded[label], seeded[other]
        with tenant_scope(cert_env, mine["partition"]) as conn:
            assert (
                _scalar(
                    conn,
                    "SELECT COUNT(*) FROM wme_lead_handoffs "
                    "WHERE handoff_uuid = :u",
                    {"u": theirs["handoff_uuid"]},
                )
                == 0
            )
            assert (
                _scalar(
                    conn,
                    "SELECT COUNT(*) FROM wme_sites s "
                    "JOIN wme_lead_handoffs h ON s.partition_key = h.partition_key "
                    "AND s.site_uuid = h.site_uuid "
                    "WHERE s.partition_key = :p",
                    {"p": theirs["partition"]},
                )
                == 0
            )
            assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 1
            assert (
                _scalar(
                    conn,
                    "SELECT pk FROM (SELECT partition_key AS pk FROM wme_sites)",
                )
                == mine["partition"]
            )


def test_pagination_beyond_tenant_scope(cert_env, seeded):
    with tenant_scope(cert_env, seeded["A"]["partition"]) as conn:
        _seed_extra_handoffs(conn, seeded, "A", 3)
    with tenant_scope(cert_env, None) as conn:
        assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 0
    with tenant_scope(cert_env, PART_B) as conn:
        assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 1
    with tenant_scope(cert_env, PART_A) as conn:
        assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 4
        page = _rows(
            conn,
            "SELECT partition_key FROM wme_lead_handoffs "
            "ORDER BY created_at LIMIT 2 OFFSET 1",
        )
        assert {r[0] for r in page} == {PART_A}


def _seed_extra_handoffs(conn, seeded, label, count):
    for i in range(count):
        conn.execute(
            text(
                "INSERT INTO wme_lead_handoffs "
                "(partition_key, handoff_uuid, session_uuid, site_uuid, "
                "marketing_connection_uuid, submission_key, "
                "confirmed_payload_hmac, consent_policy_version, "
                "recovery_state, revision, created_by, updated_by) "
                "VALUES (:p, :h, :sess, :s, :m, :key, :hmac, :consent, "
                "'Prepared', 0, :who, :who)"
            ),
            {
                "p": seeded[label]["partition"],
                "h": uuid4().hex,
                "sess": seeded[label]["session_uuid"],
                "s": seeded[label]["site_uuid"],
                "m": seeded[label]["connection_uuid"],
                "key": f"pagination-sub-{label}-{i}",
                "hmac": "a" * 64,
                "consent": CONSENT_VERSION,
                "who": OWNER_PRINCIPAL,
            },
        )


def test_pooled_connection_reuse_does_not_leak_tenant_scope(cert_env, seeded):
    conn = cert_env.runtime_engine.connect()
    try:
        with conn.begin() as txn:
            conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": PART_A})
            assert _scalar(conn, current_setting_sql()) == PART_A
            assert _scalar(conn, key_count_sql(), {"k": "seed-submission-A"}) == 1
        # Same physical connection now reused for tenant B WITHOUT a
        # new SET LOCAL: the context must be gone (SET LOCAL died with
        # the committed transaction) and B must fail closed to zero.
        with conn.begin() as txn:
            assert _scalar(conn, current_setting_sql()) == ""
            assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 0
        with conn.begin() as txn:
            conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": PART_B})
            assert _scalar(conn, key_count_sql(), {"k": "seed-submission-B"}) == 1
            assert (
                _scalar(
                    conn,
                    "SELECT partition_key FROM wme_lead_handoffs "
                    "WHERE submission_key = :k",
                    {"k": "seed-submission-B"},
                )
                == PART_B
            )
        with conn.begin() as txn:
            assert _scalar(conn, current_setting_sql()) == ""
            assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 0
    finally:
        conn.close()

def current_setting_sql():
    return "SELECT current_setting('app.tenant_id', true)"


def key_count_sql():
    return "SELECT COUNT(*) FROM wme_lead_handoffs WHERE submission_key = :k"

def test_aborted_transaction_clears_tenant_context(cert_env, seeded):
    conn = cert_env.runtime_engine.connect()
    try:
        txn = conn.begin()
        conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": PART_A})
        assert _scalar(conn, key_count_sql(), {"k": "seed-submission-A"}) == 1
        with pytest.raises(Exception):
            conn.execute(text("SELECT 1 / 0"))
        conn.rollback()
        txn2 = conn.begin()
        try:
            assert _scalar(conn, current_setting_sql()) == ""
            assert _scalar(conn, "SELECT COUNT(*) FROM wme_lead_handoffs") == 0
            conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": PART_B})
            assert _scalar(conn, key_count_sql(), {"k": "seed-submission-B"}) == 1
        finally:
            txn2.rollback()
    finally:
        conn.close()


def test_job_claim_row_touched_under_other_tenant_context(cert_env, seeded):
    dedupe = "claim-job-sim-1"
    with tenant_scope(cert_env, PART_B) as conn:
        conn.execute(
            text(
                "INSERT INTO wme_operation_attempts "
                "(partition_key, attempt_uuid, site_uuid, operation, subject_type, "
                "subject_uuid, dedupe_key, status, fence, retry_count, revision, "
                "created_by, updated_by) VALUES "
                "(:p, :a, :s, 'lead_handoff.prepared', 'lead_handoff', :sub, "
                ":dk, 'pending', 0, 0, 0, :who, :who)"
            ),
            {
                "p": PART_B,
                "a": uuid4().hex,
                "s": seeded["B"]["site_uuid"],
                "sub": seeded["B"]["handoff_uuid"],
                "dk": dedupe,
                "who": OWNER_PRINCIPAL,
            },
        )
    claim_sql = (
        "UPDATE wme_operation_attempts SET status = 'running', "
        "lease_owner = :w, fence = fence + 1 "
        "WHERE dedupe_key = :dk AND status = 'pending' AND fence = 0"
    )
    # Tenant A claims while the row belongs to B: RLS must hide it.
    with tenant_scope(cert_env, PART_A) as conn:
        conn.execute(text(claim_sql), {"w": "worker-A", "dk": dedupe})
        a_row = _scalar(
            conn,
            "SELECT COUNT(*) FROM wme_operation_attempts WHERE dedupe_key = :dk",
            {"dk": dedupe},
        )
    assert a_row == 0, "tenant A saw or mutated tenant B's job-claim row"
    with tenant_scope(cert_env, PART_B) as conn:
        conn.execute(text(claim_sql), {"w": "worker-B", "dk": dedupe})
        assert (
            _scalar(
                conn,
                "SELECT lease_owner FROM wme_operation_attempts "
                "WHERE dedupe_key = :dk",
                {"dk": dedupe},
            )
            == "worker-B"
        )


# ---------------------------------------------------------------------------
# E-AUTH-01: guard decisions live against PostgreSQL
# ---------------------------------------------------------------------------


def test_forged_actor_context_rejected(mutation_env, seeded):
    forged = {
        "partition_key": PART_A,
        "endpoint_id": "attacker-endpoint",
        "part_id": "attacker-part",
        "user_id": OWNER_PRINCIPAL,
        "roles": ["operator"],
    }
    result = CreateTenant.mutate(
        None,
        SimpleNamespace(context=forged),
        tenant_name="acme-corp",
        hmac_secret_ref="cert-secret-ref",
    )
    assert error_code(result) == "TENANT_SCOPE_INVALID"
    no_principal = SimpleNamespace(
        context={"partition_key": PART_A, "roles": ["operator"]}
    )
    result = CreateTenant.mutate(
        None,
        no_principal,
        tenant_name="acme-corp",
        hmac_secret_ref="cert-secret-ref",
    )
    assert error_code(result) == "FORBIDDEN"


def test_agent_principal_rejected_at_human_decision(mutation_env, seeded):
    result = PutAssistantConfigVersion.mutate(
        None,
        SimpleNamespace(
            context=_actor_context(
                PART_A, user_id="agent:runtime-1", roles=("agent",)
            )
        ),
        site_uuid=seeded["A"]["site_uuid"],
        consent_policy_version=CONSENT_VERSION,
        model_provider="x",
        model_name="x",
        model_terms_version="x",
    )
    assert error_code(result) == "FORBIDDEN"


def test_prepare_rejects_unknown_token(mutation_env, seeded):
    result = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token="never-issued-token",
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"note": "x"},
    )
    assert error_code(result) == "FORBIDDEN"


def test_wrong_destination_rejected(mutation_env, seeded):
    prepared = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token=VISITOR_TOKEN,
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"note": "dest"},
    )
    assert prepared.error is None and prepared.lead_handoff is not None
    bad_outcome = run_mutation(
        mutation_env,
        PART_A,
        RecordLeadHandoffOutcome,
        handoff_uuid=prepared.lead_handoff.handoff_uuid,
        outcome="teleported",
    )
    assert error_code(bad_outcome) == "CONFLICT"
    illegal_jump = run_mutation(
        mutation_env,
        PART_A,
        RecordLeadHandoffOutcome,
        handoff_uuid=prepared.lead_handoff.handoff_uuid,
        outcome="received",
        remote_receipt_reference="rcpt-1",
    )
    assert error_code(illegal_jump) == "INVALID_TRANSITION"


def test_stale_cas_revision_raises_stale_subject(mutation_env, seeded):
    prepared = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token=VISITOR_TOKEN,
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"note": "cas"},
    )
    assert prepared.error is None
    handoff_uuid = prepared.lead_handoff.handoff_uuid
    first = run_mutation(
        mutation_env,
        PART_A,
        RecordLeadHandoffOutcome,
        handoff_uuid=handoff_uuid,
        outcome="submitting",
        expected_revision=0,
    )
    assert first.error is None
    stale = run_mutation(
        mutation_env,
        PART_A,
        RecordLeadHandoffOutcome,
        handoff_uuid=handoff_uuid,
        outcome="received",
        remote_receipt_reference="rcpt-cas",
        expected_revision=0,
    )
    assert error_code(stale) == "STALE_SUBJECT"


def test_same_submission_key_changed_payload_conflicts(mutation_env, seeded):
    result = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token=VISITOR_TOKEN,
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"note": "first"},
        submission_key="conflict-key-1",
    )
    assert result.error is None
    changed = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token=VISITOR_TOKEN,
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"note": "changed-payload"},
        submission_key="conflict-key-1",
    )
    assert error_code(changed) == "CONFLICT"
    same = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token=VISITOR_TOKEN,
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"note": "first"},
        submission_key="conflict-key-1",
    )
    assert same.error is None and same.replayed is True


def test_concurrent_same_key_prepare_yields_one_row(cert_env, seeded):
    submission_key = f"race-key-{uuid4().hex[:8]}"

    repo_class = type(get_repo("lead_handoff"))

    def worker():
        session = cert_env.new_session()
        repo = repo_class()
        # A fresh repo instance per worker: the registered repo is a
        # shared singleton and Config.db_session is main-thread state.
        repo._session = lambda: session
        try:
            set_rls_context(session, PART_A)
            row, created = repo.prepare_handoff(
                session,
                partition_key=PART_A,
                site_uuid=seeded["A"]["site_uuid"],
                session_uuid=seeded["A"]["session_uuid"],
                marketing_connection_uuid=seeded["A"]["connection_uuid"],
                submission_key=submission_key,
                confirmed_payload_hmac="e" * 64,
                consent_policy_version=CONSENT_VERSION,
                actor={"principal": OWNER_PRINCIPAL},
            )
            return (row.handoff_uuid, created, None)
        except Exception as exc:  # the losing insert may hit the unique key
            session.rollback()
            return (None, False, exc)
        finally:
            session.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda _: worker(), range(4)))
    winners = [o for o in outcomes if o[1]]
    assert len({o[0] for o in winners}) == 1, outcomes
    for exc in [o[2] for o in outcomes if o[2]]:
        assert "uq_handoff_submission_key" in str(exc) or "unique" in str(
            exc
        ).lower()
    with tenant_scope(cert_env, PART_A) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_lead_handoffs WHERE submission_key = :k",
                {"k": submission_key},
            )
            == 1
        )
    # A retry after the race replays idempotently: one handoff outcome.
    session = cert_env.new_session()
    repo = repo_class()
    repo._session = lambda: session
    set_rls_context(session, PART_A)
    _, created = repo.prepare_handoff(
        session,
        partition_key=PART_A,
        site_uuid=seeded["A"]["site_uuid"],
        session_uuid=seeded["A"]["session_uuid"],
        marketing_connection_uuid=seeded["A"]["connection_uuid"],
        submission_key=submission_key,
        confirmed_payload_hmac="e" * 64,
        consent_policy_version=CONSENT_VERSION,
        actor={"principal": OWNER_PRINCIPAL},
    )
    assert created is False
    session.close()


# ---------------------------------------------------------------------------
# E-PII-01: no contact fields anywhere
# ---------------------------------------------------------------------------

CONTACT_COLUMN_RE = re.compile(
    r"email|phone|first_?name|last_?name|full_?name|transcript|"
    r"contact_name|postal|street_address",
    re.IGNORECASE,
)
EMAIL_VALUE_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_VALUE_RE = re.compile(r"\+\d{1,3}-\d{3,4}-\d{3,4}-\d{4,}")
SENTINELS = (
    "Jane Doe",
    "jane@example.com",
    "+1-555-867-5309",
    "555-867-5309",
)


def test_no_contact_columns_in_any_model():
    offending = [
        table.name
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if CONTACT_COLUMN_RE.search(column.name)
    ]
    assert offending == [], offending


def test_no_contact_values_stored_after_handoff_prepared(
    mutation_env, cert_env, seeded
):
    result = run_mutation(
        mutation_env,
        PART_A,
        PrepareLeadHandoff,
        token=VISITOR_TOKEN,
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={
            "name": "Jane Doe",
            "email": "jane@example.com",
            "phone": "+1-555-867-5309",
        },
        submission_key=None,
    )
    assert result.error is None
    for partition in (PART_A, PART_B):
        with tenant_scope(cert_env, partition) as conn:
            assert (
                _scalar(
                    conn,
                    "SELECT COUNT(*) FROM wme_lead_handoffs "
                    "WHERE recovery_state = 'Prepared'",
                )
                >= 1
            )
            for table in rls_tables():
                for row in _rows(conn, f"SELECT * FROM {table}"):
                    rendered = repr(tuple(row))
                    for sentinel in SENTINELS:
                        assert sentinel not in rendered, (table, sentinel)
                    assert not EMAIL_VALUE_RE.search(rendered), (
                        table,
                        rendered,
                    )
                    assert not PHONE_VALUE_RE.search(rendered), (
                        table,
                        rendered,
                    )


# ---------------------------------------------------------------------------
# E-03 pilot operations (S3-1/S3-2): siteReadiness projection under RLS,
# paused jobs, and restart persistence. Appended by the E-03 wave.
# The runtime role is the constrained scheduler: jobs run per-partition
# with <app.tenant_id> set, so a job can never sweep across tenants.
# ---------------------------------------------------------------------------

E03_CAPABILITY_EVIDENCE = '{"capabilities": ["lead_intake_local_only"]}'


def test_e03_readiness_projection_and_evidence_flip(cert_env, seeded, monkeypatch):
    """siteReadiness derives every field from stored rows: recorded
    evidence only, gates named when absent (plan §6)."""
    partition = seeded["A"]["partition"]
    data = seeded["A"]
    session = cert_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    from website_management_engine.utils.rls import set_rls_context

    set_rls_context(session, partition)
    info = SimpleNamespace(context=_actor_context(partition))
    try:
        from website_management_engine.queries.site_readiness import (
            resolve_site_readiness,
        )

        readiness = resolve_site_readiness(info, site_id=data["site_uuid"])
        assert readiness.site_id == data["site_uuid"]
        # The seed config version was never activated by put/activate:
        # pointer set, recorded status <'active'> -> not active (draft).
        assert readiness.config_version_state == "draft"
        assert readiness.marketing_connection_state == "active"
        # Seed recorded readiness_evidence = {} — certification is an
        # explicit open gate, never a green default.
        assert readiness.intake_certified is False
        assert "marketing-intake-certification" in readiness.open_gates
        assert "assistant-config-not-active" in readiness.open_gates
        assert readiness.expired_sessions == 0
        assert readiness.pending_reconciliations == 0
        assert readiness.open_monitoring_events == 0
        assert readiness.recent_failed_attempts == 0

        # Record capability evidence (E-PII-01-safe: capability names
        # only), then expire one session, then reproject.
        with tenant_scope(cert_env, partition) as conn:
            conn.execute(
                text("UPDATE wme_marketing_connections SET readiness_evidence = CAST(:evid AS jsonb) WHERE partition_key = :p AND connection_uuid = :c"),
                {"evid": E03_CAPABILITY_EVIDENCE, "p": partition, "c": data["connection_uuid"]},
            )
            conn.execute(
                text(
                    "INSERT INTO wme_assistant_sessions "
                    "(partition_key, session_uuid, site_uuid, config_version_uuid, "
                    "token_hash, owner_principal, status, expires_at, "
                    "bounded_task_refs, revision, created_by, updated_by) "
                    "VALUES (:p, :sess, :s, :c, :th, :owner, 'active', "
                    "now() - interval '1 hour', '{}', 0, :who, :who)"
                ),
                {
                    "p": partition,
                    "sess": uuid4().hex,
                    "s": data["site_uuid"],
                    "c": data["config_version_uuid"],
                    "th": hashlib.sha256(b"due-session").hexdigest(),
                    "owner": OWNER_PRINCIPAL,
                    "who": OWNER_PRINCIPAL,
                },
            )
        fresh = resolve_site_readiness(info, site_id=data["site_uuid"])
        assert fresh.intake_certified is True
        assert "marketing-intake-certification" not in fresh.open_gates
        assert fresh.expired_sessions == 1
        # No PII ever surfaces: the projection exposes counts and names.
        assert all(
            isinstance(value, (int, str, list, bool))
            for value in [
                fresh.open_monitoring_events,
                fresh.recent_failed_attempts,
                fresh.expired_sessions,
                fresh.pending_reconciliations,
            ]
        )
    finally:
        session.close()


def test_e03_jobs_paused_by_default_and_reconciliation_drill(
    cert_env, seeded, monkeypatch
):
    """Jobs are registered PAUSED; explicit invocation effects commit
    and read back from a fresh session (stop-start semantics without a
    container restart; live restart/restore with Marketing-local
    evidence remains the E-03 exit gate)."""
    from website_management_engine.rules import enabled_jobs
    from website_management_engine.rules.receipt_reconciliation import (
        reconcile_pending_handoffs,
    )
    from website_management_engine.rules.session_expiry import (
        expire_due_sessions,
    )
    from website_management_engine.utils.rls import set_rls_context

    assert list(enabled_jobs()) == []
    partition = seeded["A"]["partition"]
    data = seeded["A"]
    # Drive the seeded Prepared handoff to PendingReconciliation
    # through its guarded repository transition (as a crashed worker
    # would leave it), under a real transaction.
    session = cert_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    try:
        from website_management_engine.models.repositories import get_repo

        set_rls_context(session, partition)
        handoff_row = get_repo("lead_handoff")._get_row(
            partition, data["handoff_uuid"]
        )
        row, created = get_repo("lead_handoff").record_outcome(
            session,
            partition_key=partition,
            handoff_uuid=data["handoff_uuid"],
            target_state="Submitting",
            remote_receipt_reference=None,
            actor={
                "principal": OWNER_PRINCIPAL,
                "kind": "person",
                "on_behalf_of": None,
                "partition_key": partition,
                "roles": ["operator"],
            },
        )
        session.commit()
        row, created = get_repo("lead_handoff").record_outcome(
            session,
            partition_key=partition,
            handoff_uuid=data["handoff_uuid"],
            target_state="PendingReconciliation",
            remote_receipt_reference=None,
            actor={
                "principal": OWNER_PRINCIPAL,
                "kind": "person",
                "on_behalf_of": None,
                "partition_key": partition,
                "roles": ["operator"],
            },
        )
        session.commit()

        # Session expiry job: one committed invocation effect.
        session = cert_env.new_session()
        monkeypatch.setattr(Config, "db_session", session, raising=False)
        set_rls_context(session, partition)
        summary = expire_due_sessions(session=session)
        # The seed session is not due (expires_at = now + 1h); the
        # only due row is the session the projection test inserted.
        assert summary["closed"] == 1

        # Reconciliation sweep with a FIXTURE receipt lookup (the
        # Marketing-certified lookup is the E-03 exit gate; the sweep
        # is keyed by the ORIGINAL submission key and mints no new one).
        def lookup(handoff, connection):
            assert handoff["submission_key"].startswith("seed-submission-")
            return {
                "outcome": "received",
                "remote_receipt_reference": "fixture-receipt-e03",
            }

        summary = reconcile_pending_handoffs(session=session, lookup=lookup)
        assert summary == {
            "reviewed": 1,
            "received": 1,
            "failed": 0,
            "still_pending": 0,
            "stale_submitting": 0,
        }

        # Restart persistence: a brand-new session over the same pool
        # reads the committed state back (fresh transaction, fresh RLS
        # context).
        fresh = cert_env.new_session()
        set_rls_context(fresh, partition)
        handoff = get_repo("lead_handoff")._get_row(
            partition, data["handoff_uuid"]
        )
        assert handoff.recovery_state == "Received"
        assert handoff.remote_receipt_reference == "fixture-receipt-e03"
        # Never re-minted: the original transport key survives.
        assert handoff.submission_key == f"seed-submission-A"
        fresh.close()

        # Retention sweep against fixture receipts: seeded handoff is
        # fresh (no terminal row past a window) — nothing flagged.
        from website_management_engine.rules.handoff_retention import (
            apply_handoff_retention,
        )

        session = cert_env.new_session()
        set_rls_context(session, partition)
        assert apply_handoff_retention(session=session)["flagged"] == 0
    finally:
        session.close()


def test_sweep_recovers_a_stale_submitting_handoff_under_row_security(
    cert_env, seeded, monkeypatch
):
    from website_management_engine.rules.receipt_reconciliation import (
        reconcile_pending_handoffs,
    )
    from website_management_engine.utils.rls import set_rls_context

    partition = seeded["B"]["partition"]
    data = seeded["B"]
    submission_key = "seed-submission-stale-submitting"
    actor = {
        "principal": OWNER_PRINCIPAL,
        "kind": "person",
        "on_behalf_of": None,
        "partition_key": partition,
        "roles": ["operator"],
    }
    session = cert_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    try:
        from website_management_engine.models.repositories import get_repo

        set_rls_context(session, partition)
        handoff_repo = get_repo("lead_handoff")
        handoff, _ = handoff_repo.prepare_handoff(
            session,
            partition_key=partition,
            site_uuid=data["site_uuid"],
            session_uuid=data["session_uuid"],
            marketing_connection_uuid=data["connection_uuid"],
            submission_key=submission_key,
            confirmed_payload_hmac="a" * 64,
            consent_policy_version=CONSENT_VERSION,
            actor=actor,
        )
        handoff_uuid = handoff.handoff_uuid
        row, _ = handoff_repo.record_outcome(
            session,
            partition_key=partition,
            handoff_uuid=handoff_uuid,
            target_state="Submitting",
            remote_receipt_reference=None,
            actor=actor,
        )
        session.commit()
        row.updated_at = datetime.datetime.now(
            datetime.timezone.utc
        ) - datetime.timedelta(days=2)
        session.commit()

        def lookup(handoff, connection):
            assert handoff["submission_key"] == submission_key
            return {
                "outcome": "received",
                "remote_receipt_reference": "fixture-receipt-e03-stale",
            }

        summary = reconcile_pending_handoffs(session=session, lookup=lookup)
        assert summary["received"] == 1
        assert summary["stale_submitting"] == 1

        fresh = cert_env.new_session()
        set_rls_context(fresh, partition)
        handoff = (
            fresh.query(LeadHandoffModel)
            .filter_by(partition_key=partition, handoff_uuid=handoff_uuid)
            .first()
        )
        assert handoff.recovery_state == "Received"
        assert handoff.remote_receipt_reference == "fixture-receipt-e03-stale"
        assert handoff.submission_key == submission_key
        fresh.close()
    finally:
        session.close()


def test_e03_retention_flag_pii_free_and_idempotent(cert_env, seeded, monkeypatch):
    """A terminal handoff past the tenant-pending default window emits
    one deduped, PII-free outbox flag; reruns emit nothing new."""
    from website_management_engine.rules.handoff_retention import (
        apply_handoff_retention,
    )
    from website_management_engine.utils.rls import set_rls_context

    partition = seeded["A"]["partition"]
    data = seeded["A"]
    session = cert_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    try:
        with tenant_scope(cert_env, partition) as conn:
            conn.execute(
                text(
                    "UPDATE wme_lead_handoffs SET updated_at = "
                    "now() - interval '400 days' "
                    "WHERE partition_key = :p AND handoff_uuid = :h"
                ),
                {"p": partition, "h": data["handoff_uuid"]},
            )
            assert (
                _scalar(
                    conn,
                    "SELECT COUNT(*) FROM wme_outbox_events "
                    "WHERE operation = 'lead_handoff.retention_window_open'",
                )
                == 0
            )
        from website_management_engine.models.repositories import get_repo

        set_rls_context(session, partition)
        summary = apply_handoff_retention(session=session)
        assert summary == {"reviewed": 1, "flagged": 1}
        session.commit()
        # Idempotent rerun: the deduped sweep flags nothing new.
        assert apply_handoff_retention(session=session)["flagged"] == 0
        session.commit()
        with tenant_scope(cert_env, partition) as conn:
            events = _rows(
                conn,
                "SELECT payload FROM wme_outbox_events "
                "WHERE operation = 'lead_handoff.retention_window_open'",
            )
            assert len(events) == 1
            rendered = repr(tuple(events[0]))
            # E-PII-01: identifiers and fingerprint only — no contact
            # values are in the engine at all (verified above), and no
            # email- or phone-shaped text reaches the flag payload.
            assert EMAIL_VALUE_RE.search(rendered) is None
            assert PHONE_VALUE_RE.search(rendered) is None
    finally:
        session.close()


# ---------------------------------------------------------------------------
# E-05 content governance + human review (phase 3). Appended additively.
# The runtime role (non-superuser, no BYPASSRLS) drives every mutation
# with SET LOCAL tenant context, so writes prove RLS-readability of the
# new tables and cross-tenant invisibility by construction.
# ---------------------------------------------------------------------------

E05_PARTITION_A = PART_A
E05_PARTITION_B = PART_B


def test_e05_new_tables_rls_enabled_forced_with_partition_policy(cert_env):
    from website_management_engine.utils.rls import _CONTENT_RLS_TABLES

    with cert_env.owner_engine.connect() as conn:
        for table_name in _CONTENT_RLS_TABLES:
            full = prefixed_table_name(table_name)
            row = _rows(
                conn,
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = :n AND relnamespace = "
                "(SELECT oid FROM pg_namespace WHERE nspname = 'public')",
                {"n": full},
            )
            assert row == [(True, True)], full
            policy = _rows(
                conn,
                "SELECT policyname FROM pg_policies "
                "WHERE schemaname = 'public' AND tablename = :n "
                "AND policyname = :pn",
                {"n": full, "pn": POLICY_NAME},
            )
            assert policy, f"{full} missing {POLICY_NAME}"


def prefixed_table_name(table_name):
    from website_management_engine.models.postgresql.base import prefixed_table
    return prefixed_table(table_name)


def _e05_seed_collection(cert_env, seeded, label):
    """One content collection under the tenant's RLS context."""
    from website_management_engine.models.repositories import get_repo
    from website_management_engine.utils.rls import set_rls_context

    session = cert_env.new_session()
    set_rls_context(session, seeded[label]["partition"])
    collection = get_repo("content_collection").insert(
        session,
        partition_key=seeded[label]["partition"],
        site_uuid=seeded[label]["site_uuid"],
        name="Pages",
        slug="pages",
        source="manual",
        actor={"principal": OWNER_PRINCIPAL},
    )
    session.commit()
    collection_uuid = collection.collection_uuid
    session.close()
    return collection_uuid


def test_e05_agent_principal_rejected_at_content_decision_endpoint(
    cert_env, mutation_env, seeded
):
    """E-AUTH-01 over E-05: an agent principal (and one wearing a
    misleading human role) is rejected at recordContentDecision, and a
    caller-supplied approved_by is rejected for the approver too."""
    from website_management_engine.mutations.record_content_decision import (
        RecordContentDecision,
    )

    agent = RecordContentDecision.mutate(
        None,
        SimpleNamespace(
            context=_actor_context(
                E05_PARTITION_A, user_id="agent:runtime-1", roles=("agent",)
            )
        ),
        request_uuid="nonexistent",
        action="approve",
        subject_hash="0" * 64,
    )
    assert error_code(agent) == "FORBIDDEN"
    poisoned = RecordContentDecision.mutate(
        None,
        SimpleNamespace(
            context=_actor_context(
                E05_PARTITION_A,
                user_id="agent:runtime-1",
                roles=("approver",),
            )
        ),
        request_uuid="nonexistent",
        action="approve",
        subject_hash="0" * 64,
    )
    assert error_code(poisoned) == "FORBIDDEN"
    approved_by = RecordContentDecision.mutate(
        None,
        SimpleNamespace(context=_actor_context(E05_PARTITION_A)),
        request_uuid="nonexistent",
        action="approve",
        subject_hash="0" * 64,
        approved_by="someone-else",
    )
    assert error_code(approved_by) == "FORBIDDEN"
    with tenant_scope(cert_env, E05_PARTITION_A) as conn:
        assert (
            _scalar(conn, "SELECT COUNT(*) FROM wme_approval_decisions") == 0
        )


def test_e05_full_content_decision_flow_under_rls(mutation_env, cert_env, seeded):
    """putContentDraft -> createContentVersion -> requestContentReview ->
    recordContentDecision, with stale subject hash and stale CAS both
    rejected as STALE_SUBJECT, the decided actor server-derived, and
    decisionRequestList as the readable history."""
    from sqlalchemy import text as sql_text
    from website_management_engine.mutations.create_content_version import (
        CreateContentVersion,
    )
    from website_management_engine.mutations.put_content_draft import (
        PutContentDraft,
    )
    from website_management_engine.mutations.record_content_decision import (
        RecordContentDecision,
    )
    from website_management_engine.mutations.request_content_review import (
        RequestContentReview,
    )
    from website_management_engine.queries.decision_request import (
        resolve_decision_request_list,
    )
    from website_management_engine.utils.rls import set_rls_context

    partition = seeded["A"]["partition"]
    collection_uuid = _e05_seed_collection(cert_env, seeded, "A")
    session = mutation_env.session
    set_rls_context(session, partition)

    draft = run_mutation(
        mutation_env, partition, PutContentDraft,
        site_uuid=seeded["A"]["site_uuid"],
        collection_uuid=collection_uuid,
        slug=f"about-{uuid4().hex[:8]}",
        title="About",
        content={"body": "certified flow"},
    )
    assert draft.error is None, draft.error.message
    document_uuid = draft.content_document.document_uuid

    stale_draft = run_mutation(
        mutation_env, partition, PutContentDraft,
        document_uuid=document_uuid,
        locale="en",
        content={"body": "stale"},
        expected_revision=99,
    )
    assert error_code(stale_draft) == "STALE_SUBJECT"

    version = run_mutation(
        mutation_env, partition, CreateContentVersion,
        document_uuid=document_uuid, locale="en",
    )
    assert version.error is None and version.replayed is False
    replay = run_mutation(
        mutation_env, partition, CreateContentVersion,
        document_uuid=document_uuid, locale="en",
    )
    assert replay.error is None and replay.replayed is True
    assert (
        replay.content_version.version_uuid
        == version.content_version.version_uuid
    )

    request = run_mutation(
        mutation_env, partition, RequestContentReview,
        subject_uuid=version.content_version.version_uuid,
    )
    assert request.error is None
    subject_hash = version.content_version.content_hash

    wrong_hash = run_mutation(
        mutation_env, partition, RecordContentDecision,
        request_uuid=request.decision_request.request_uuid,
        action="approve",
        subject_hash="f" * 64,
        destination="workbench",
    )
    assert error_code(wrong_hash) == "STALE_SUBJECT"
    stale_revision = run_mutation(
        mutation_env, partition, RecordContentDecision,
        request_uuid=request.decision_request.request_uuid,
        action="approve",
        subject_hash=subject_hash,
        expected_revision=999,
    )
    assert error_code(stale_revision) == "STALE_SUBJECT"

    decided = run_mutation(
        mutation_env, partition, RecordContentDecision,
        request_uuid=request.decision_request.request_uuid,
        action="approve",
        subject_hash=subject_hash,
        destination="workbench",
    )
    assert decided.error is None, decided.error.message
    assert decided.decision.decided_by == OWNER_PRINCIPAL
    assert decided.decision.actor_kind == "person"
    assert decided.decision.subject_hash == subject_hash
    assert decided.decision_request.status == "decided"

    # A second decision over the decided request conflicts.
    again = run_mutation(
        mutation_env, partition, RecordContentDecision,
        request_uuid=request.decision_request.request_uuid,
        action="reject",
        subject_hash=subject_hash,
    )
    assert error_code(again) == "CONFLICT"

    # History: decisionRequestList under the runtime role's RLS scope.
    set_rls_context(session, partition)
    info = SimpleNamespace(context=_actor_context(partition))
    requests = resolve_decision_request_list(info, status="decided")
    assert any(
        item.subject_hash == subject_hash
        for item in requests.decision_request_list
    )
    requests = resolve_decision_request_list(info, status="pending")
    assert requests.decision_request_list == []

    # Provenance and exact subject binding landed in the audit tables.
    with tenant_scope(cert_env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_human_actions "
                "WHERE actor_principal = :who AND subject_hash = :h",
                {"who": OWNER_PRINCIPAL, "h": subject_hash},
            )
            == 1
        )
        source_hash = _scalar(
            conn,
            "SELECT source_hash FROM wme_content_versions "
            "WHERE content_hash = :h",
            {"h": subject_hash},
        )
    assert source_hash is None  # manual snapshot carries no git hash


def test_e05_concurrent_decisions_record_exactly_one_decision(
    cert_env, mutation_env, seeded, monkeypatch
):
    """Two decisions reach one pending request: session A reads it as
    pending and pauses before writing, session B records a decision and
    commits, then session A finishes. Exactly one decision row may
    exist afterwards and the request must point at it; A's attempt is
    refused with a structured CONFLICT. The interleave is
    deterministic: A's read of the request row is where B's whole
    decision runs, under B's own session."""
    from website_management_engine.models.repositories.decision_request_repo import (
        DecisionRequestPGRepository,
    )
    from website_management_engine.utils.errors import CONFLICT, EngineError
    from website_management_engine.utils.rls import set_rls_context

    partition = seeded["A"]["partition"]
    actor = {"principal": OWNER_PRINCIPAL, "kind": "person"}
    subject_hash = "d" * 64
    seed_session = cert_env.new_session()
    set_rls_context(seed_session, partition)
    request, _ = get_repo("decision_request").submit_request(
        seed_session,
        partition_key=partition,
        site_uuid=seeded["A"]["site_uuid"],
        subject_type="content_version",
        subject_uuid=uuid4().hex,
        subject_hash=subject_hash,
        request_type="content_review",
        actor=actor,
    )
    request_uuid = request.request_uuid
    seed_session.commit()
    seed_session.close()

    session_a = mutation_env.session
    session_b = cert_env.new_session()
    set_rls_context(session_a, partition)
    set_rls_context(session_b, partition)
    repo = get_repo("decision_request")
    decision_args = dict(
        partition_key=partition,
        request_uuid=request_uuid,
        action="approve",
        destination="workbench",
        subject_hash=subject_hash,
        actor=actor,
        expected_revision=0,
    )
    read_row = DecisionRequestPGRepository.require
    interleaved = {"done": False}

    def read_as_pending_then_let_b_decide(self, key, uuid_arg):
        row = read_row(self, key, uuid_arg)
        if not interleaved["done"]:
            interleaved["done"] = True
            monkeypatch.setattr(Config, "db_session", session_b, raising=False)
            try:
                repo.record_decision(session_b, **decision_args)
            finally:
                monkeypatch.setattr(Config, "db_session", session_a, raising=False)
        return row

    monkeypatch.setattr(
        DecisionRequestPGRepository, "require", read_as_pending_then_let_b_decide
    )
    second = None
    try:
        repo.record_decision(session_a, **decision_args)
    except Exception as exc:
        second = exc
    finally:
        session_a.rollback()
        session_b.close()

    with cert_env.owner_engine.connect() as conn:
        decisions = _rows(
            conn,
            "SELECT decision_uuid, action FROM wme_approval_decisions "
            "WHERE partition_key = :p AND request_uuid = :r ORDER BY created_at",
            {"p": partition, "r": request_uuid},
        )
        request_row = _rows(
            conn,
            "SELECT status, revision, resolved_decision_uuid "
            "FROM wme_decision_requests WHERE partition_key = :p "
            "AND request_uuid = :r",
            {"p": partition, "r": request_uuid},
        )
    assert isinstance(second, EngineError) and second.code == CONFLICT, (
        f"the in-flight second decision surfaced {second!r}; "
        f"decision rows: {decisions}; request row: {request_row}"
    )
    assert len(decisions) == 1, decisions
    assert request_row == [("decided", 1, decisions[0][0])], request_row


def test_e05_shadow_import_repeatable_under_rls(mutation_env, cert_env, seeded):
    """Re-importing the same pinned commit is a replay: one batch, one
    collection, one document, one version; provenance carries the
    pinned commit and source hash; nothing new appears from the
    second call."""
    from website_management_engine.mutations.import_shadow_content import (
        ImportShadowContent,
    )
    from website_management_engine.utils.rls import set_rls_context

    partition = seeded["A"]["partition"]
    pinned_commit = uuid4().hex
    source_hash = "c" * 64
    documents = [
        {
            "collection": {"name": "Imported", "slug": "imported"},
            "slug": f"imported-{uuid4().hex[:8]}",
            "title": "Imported",
            "locale": "en",
            "content": {"body": "shadow"},
        }
    ]
    args = dict(
        site_uuid=seeded["A"]["site_uuid"],
        source_type="git",
        source_ref="https://git.example/site",
        pinned_commit=pinned_commit,
        source_hash=source_hash,
        documents=documents,
    )
    first = run_mutation(mutation_env, partition, ImportShadowContent, **args)
    assert first.error is None, first.error.message
    assert first.replayed is False
    assert first.import_batch.pinned_commit == pinned_commit
    assert first.import_batch.source_hash == source_hash
    replay = run_mutation(mutation_env, partition, ImportShadowContent, **args)
    assert replay.error is None and replay.replayed is True
    assert replay.import_batch.batch_uuid == first.import_batch.batch_uuid
    with tenant_scope(cert_env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_import_batches WHERE pinned_commit = :c",
                {"c": pinned_commit},
            )
            == 1
        )
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_content_versions "
                "WHERE source_ref = :r AND source_hash = :h",
                {"r": "https://git.example/site", "h": source_hash},
            )
            == 1
        )
        counts = _rows(
            conn,
            "SELECT (SELECT COUNT(*) FROM wme_content_collections), "
            "(SELECT COUNT(*) FROM wme_content_documents)",
        )
        assert counts[0][0] == counts[0][1]


def test_e05_versions_have_no_mutation_path_under_rls(mutation_env, seeded):
    """The only version writer is insert-only: a repository-level
    update attempt refuses, and a same-hash create replays instead of
    duplicating (proven above in the flow test)."""
    import pytest as _pytest
    from website_management_engine.models.repositories import get_repo
    from website_management_engine.utils.rls import set_rls_context

    partition = seeded["A"]["partition"]
    session = mutation_env.session
    set_rls_context(session, partition)
    with _pytest.raises(ValueError):
        get_repo("content_version").insert_update(
            SimpleNamespace(context=_actor_context(partition)),
            partition_key=partition,
            version_uuid="nonexistent",
            content={"body": "tampered"},
        )


# ---------------------------------------------------------------------------
# E-REL-01 / E-OPS-01: release integrity (E-06, migration 0004)
# ---------------------------------------------------------------------------


def _seed_release_target(cert_env, partition, site_uuid):
    target_uuid = uuid4().hex
    with tenant_scope(cert_env, partition) as conn:
        conn.execute(
            text(
                "INSERT INTO wme_deployment_targets "
                "(partition_key, target_uuid, site_uuid, provider, "
                "account_ref, status, revision, created_by, updated_by) "
                "VALUES (:p, :t, :s, 'ftp', 'acct-cert', 'authorized', "
                "0, :who, :who)"
            ),
            {
                "p": partition,
                "t": target_uuid,
                "s": site_uuid,
                "who": OWNER_PRINCIPAL,
            },
        )
    return target_uuid


def _release_items(count=1):
    return [
        {
            "item_type": "content_version",
            "subject_uuid": uuid4().hex,
            "subject_hash": "a" * 64,
            "exact_version": f"v{i}",
        }
        for i in range(count)
    ]


def _decide_release(mutation_env, partition, manifest_hash):
    from website_management_engine.mutations.record_content_decision import (
        RecordContentDecision,
    )
    request_uuid = mutation_env.session.execute(
        text(
            "SELECT request_uuid FROM wme_decision_requests "
            "WHERE subject_type = 'release_manifest' "
            "ORDER BY created_at DESC LIMIT 1"
        )
    ).scalar()
    return run_mutation(
        mutation_env,
        partition,
        RecordContentDecision,
        request_uuid=request_uuid,
        action="approve",
        subject_hash=manifest_hash,
    )


def test_e06_rls_registry_covers_release_tables(cert_env):
    """Every migration-0004 table is enabled+forced with the shared
    tenant_isolation policy, and the utility audit passes under the
    constrained runtime role."""
    from website_management_engine.utils.rls import (
        _RELEASE_RLS_TABLES,
        all_rls_tables,
        verify_rls_policies,
    )

    for name in _RELEASE_RLS_TABLES:
        assert name in all_rls_tables()
    with cert_env.owner_engine.connect() as conn:
        for name in _RELEASE_RLS_TABLES:
            assert _rows(
                conn,
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname = :n",
                {"n": f"wme_{name}"},
            ) == [(True, True)], name
            assert _scalar(
                conn,
                "SELECT COUNT(*) FROM pg_policies WHERE schemaname = "
                "'public' AND tablename = :n AND policyname = :pn",
                {"n": f"wme_{name}", "pn": POLICY_NAME},
            ) >= 1, name
    verify_rls_policies(cert_env.runtime_engine)


def test_e_rel_01_exact_freeze_authorization_and_target_binding(
    mutation_env, cert_env, seeded
):
    """Exact-hash freeze dedupe, the v0.3 approval chain, and the
    fenced begin: replay, stale hash, missing decision, tenant scope."""
    from website_management_engine.mutations.release import (
        BeginDeployRun,
        FreezeReleaseManifest,
    )
    from website_management_engine.mutations.record_content_decision import (
        RecordContentDecision,
    )
    import json

    a = seeded["A"]
    partition, site_uuid = a["partition"], a["site_uuid"]
    target_uuid = _seed_release_target(cert_env, partition, site_uuid)
    items = _release_items(2)
    args = dict(
        site_uuid=site_uuid,
        target_uuid=target_uuid,
        items=[json.dumps(i) for i in items],
        title="E-REL-01 release",
    )
    first = run_mutation(mutation_env, partition, FreezeReleaseManifest, **args)
    assert first.error is None, first.error.message
    assert first.replayed is False
    manifest = first.release_manifest
    assert manifest.status == "frozen"
    assert len(manifest.manifest_hash) == 64

    # Duplicate freeze replays: identical items hash identically, no
    # second manifest row (content-hash idempotency).
    duplicate = run_mutation(
        mutation_env, partition, FreezeReleaseManifest, **args
    )
    assert duplicate.error is None and duplicate.replayed is True
    assert duplicate.release_manifest.manifest_uuid == manifest.manifest_uuid
    with tenant_scope(cert_env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_release_manifests "
                "WHERE manifest_hash = :h",
                {"h": manifest.manifest_hash},
            )
            == 1
        )
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_release_items "
                "WHERE manifest_uuid = :m",
                {"m": manifest.manifest_uuid},
            )
            == 2
        )
        assert (
            _scalar(
                conn,
                "SELECT status FROM wme_check_runs WHERE manifest_uuid = :m",
                {"m": manifest.manifest_uuid},
            )
            == "passed"
        )

    # Wrong expected hash: STALE_SUBJECT.
    stale = run_mutation(
        mutation_env,
        partition,
        BeginDeployRun,
        manifest_uuid=manifest.manifest_uuid,
        expected_manifest_hash="0" * 64,
    )
    assert error_code(stale) == "STALE_SUBJECT"
    # Missing decision: FORBIDDEN — the manifest waits for its human
    # approval through recordContentDecision.
    unauthorized = run_mutation(
        mutation_env,
        partition,
        BeginDeployRun,
        manifest_uuid=manifest.manifest_uuid,
        expected_manifest_hash=manifest.manifest_hash,
    )
    assert error_code(unauthorized) == "FORBIDDEN"

    decision = _decide_release(
        mutation_env, partition, manifest.manifest_hash
    )
    assert decision.error is None, decision.error.message

    # An edited item set freezes to a different manifest hash; the
    # prior approval binds the old hash, so the edited manifest is
    # unauthorized implicitly (edits invalidate affected authorization).
    edited = dict(args, items=[json.dumps(i) for i in _release_items(1)])
    second = run_mutation(mutation_env, partition, FreezeReleaseManifest, **edited)
    assert second.error is None
    assert second.release_manifest.manifest_hash != manifest.manifest_hash
    denied = run_mutation(
        mutation_env,
        partition,
        BeginDeployRun,
        manifest_uuid=second.release_manifest.manifest_uuid,
        expected_manifest_hash=second.release_manifest.manifest_hash,
    )
    assert error_code(denied) == "FORBIDDEN"

    # Fenced begin with the exact hash; a retry replays the claim.
    begin = run_mutation(
        mutation_env,
        partition,
        BeginDeployRun,
        manifest_uuid=manifest.manifest_uuid,
        expected_manifest_hash=manifest.manifest_hash,
    )
    assert begin.error is None, begin.error.message
    assert begin.replayed is False
    fence_token = begin.deploy_run.fence_token
    assert fence_token and (begin.deploy_run.fence_token_hash != fence_token)
    replay_begin = run_mutation(
        mutation_env,
        partition,
        BeginDeployRun,
        manifest_uuid=manifest.manifest_uuid,
        expected_manifest_hash=manifest.manifest_hash,
    )
    assert replay_begin.error is None and replay_begin.replayed is True
    assert (
        replay_begin.deploy_run.deploy_run_uuid
        == begin.deploy_run.deploy_run_uuid
    )

    # E-REL-01 target match: the same manifest UUID is invisible under
    # tenant B's RLS scope -> TENANT_SCOPE_INVALID, not a leak.
    b_partition = seeded["B"]["partition"]
    foreign = run_mutation(
        mutation_env,
        b_partition,
        BeginDeployRun,
        manifest_uuid=manifest.manifest_uuid,
        expected_manifest_hash=manifest.manifest_hash,
    )
    assert error_code(foreign) == "TENANT_SCOPE_INVALID"
    return manifest, begin.deploy_run, fence_token


def test_e_ops_01_stale_fence_reconciliation_and_signed_observation(
    mutation_env, cert_env, seeded
    ):
    """E-OPS-01: fence tokens gate renew/complete/observe; a wrong
    token is FORBIDDEN, an expired lease with an unknown or even a
    completed outcome parks the run in pending_reconciliation (never
    auto-marked failed), observations are signature-gated, replay-
    protected, and cross-tenant runs leak nothing."""
    from website_management_engine.mutations.release import (
        AppendProviderDeployment,
        CompleteDeployRun,
        RenewDeployLease,
        FreezeReleaseManifest,
        BeginDeployRun,
    )
    import json

    from website_management_engine.utils.crypto import hmac_payload

    manifest, run, fence_token = (
        test_e_rel_01_exact_freeze_authorization_and_target_binding(
            mutation_env, cert_env, seeded
        )
    )
    partition = seeded["A"]["partition"]
    b_partition = seeded["B"]["partition"]

    wrong_renew = run_mutation(
        mutation_env, partition, RenewDeployLease,
        deploy_run_uuid=run.deploy_run_uuid, fence_token="f" * 64,
    )
    assert error_code(wrong_renew) == "FORBIDDEN"
    renewed = run_mutation(
        mutation_env, partition, RenewDeployLease,
        deploy_run_uuid=run.deploy_run_uuid, fence_token=fence_token,
    )
    assert renewed.error is None, renewed.error.message

    observation = {"url": f"https://cdn/{run.deploy_run_uuid[:8]}", "bytes": 7}
    signature = hmac_payload(HMAC_KEY, observation)
    bad_signature = run_mutation(
        mutation_env, partition, AppendProviderDeployment,
        deploy_run_uuid=run.deploy_run_uuid, fence_token=fence_token,
        observation=observation, signature="0" * 64,
    )
    assert error_code(bad_signature) == "FORBIDDEN"
    with tenant_scope(cert_env, partition) as conn:
        assert (
            _scalar(conn, "SELECT COUNT(*) FROM wme_provider_deployments")
            == 0
        )
        assert (
            _scalar(conn, "SELECT COUNT(*) FROM wme_webhook_receipts") == 0
        )

    # Another tenant's deploy run is invisible: TENANT_SCOPE_INVALID.
    cross_tenant = run_mutation(
        mutation_env, b_partition, AppendProviderDeployment,
        deploy_run_uuid=run.deploy_run_uuid, fence_token=fence_token,
        observation={"different": 1}, signature=signature,
    )
    assert error_code(cross_tenant) == "TENANT_SCOPE_INVALID"

    observed = run_mutation(
        mutation_env, partition, AppendProviderDeployment,
        deploy_run_uuid=run.deploy_run_uuid, fence_token=fence_token,
        observation=observation, signature=signature,
    )
    assert observed.error is None, observed.error.message
    assert observed.replayed is False
    observation_replay = run_mutation(
        mutation_env, partition, AppendProviderDeployment,
        deploy_run_uuid=run.deploy_run_uuid, fence_token=fence_token,
        observation=observation, signature=signature,
    )
    assert observation_replay.replayed is True
    assert (
        observation_replay.provider_deployment.observation_hash
        == observed.provider_deployment.observation_hash
    )

    # Expire the lease, then present a confident completion claim from
    # the stale worker: the run must NOT become completed/failed. Plan
    # §7: lease expiry alone does not prove the write failed.
    with tenant_scope(cert_env, partition) as conn:
        conn.execute(
            text(
                "UPDATE wme_deploy_runs SET lease_expires_at = "
                "now() - interval '1 minute' WHERE deploy_run_uuid = :u"
            ),
            {"u": run.deploy_run_uuid},
        )
    stale_completion = run_mutation(
        mutation_env, partition, CompleteDeployRun,
        deploy_run_uuid=run.deploy_run_uuid, fence_token=fence_token,
        outcome="completed", evidence={"url": observation["url"]},
    )
    assert stale_completion.error is None, stale_completion.error.message
    assert stale_completion.deploy_run.status == "pending_reconciliation"
    assert stale_completion.deploy_run.outcome is None
    with tenant_scope(cert_env, partition) as conn:
        stored = _rows(
            conn,
            "SELECT status, outcome, evidence ->> 'claimed_outcome' "
            "FROM wme_deploy_runs WHERE deploy_run_uuid = :u",
            {"u": run.deploy_run_uuid},
        )
        assert stored == [("pending_reconciliation", None, "completed")]

    # A fresh claim on a second manifest runs the clean completion path:
    # unknown parks reconciliation, wrong token refused, terminal
    # outcome replay.
    a = seeded["A"]
    other_target = _seed_release_target(cert_env, partition, a["site_uuid"])
    second_items = _release_items(1)
    manifest2 = run_mutation(
        mutation_env, partition, FreezeReleaseManifest,
        site_uuid=a["site_uuid"], target_uuid=other_target,
        items=[json.dumps(i) for i in second_items], title="E-OPS-01 second",
    )
    assert manifest2.error is None
    _decide_release(mutation_env, partition, manifest2.release_manifest.manifest_hash)
    begin2 = run_mutation(
        mutation_env, partition, BeginDeployRun,
        manifest_uuid=manifest2.release_manifest.manifest_uuid,
        expected_manifest_hash=manifest2.release_manifest.manifest_hash,
    )
    assert begin2.error is None, begin2.error.message
    wrong_complete = run_mutation(
        mutation_env, partition, CompleteDeployRun,
        deploy_run_uuid=begin2.deploy_run.deploy_run_uuid,
        fence_token="f" * 64, outcome="failed",
    )
    assert error_code(wrong_complete) == "FORBIDDEN"
    finished = run_mutation(
        mutation_env, partition, CompleteDeployRun,
        deploy_run_uuid=begin2.deploy_run.deploy_run_uuid,
        fence_token=begin2.deploy_run.fence_token, outcome="failed",
    )
    assert finished.error is None, finished.error.message
    assert finished.deploy_run.status == "failed"
    assert finished.deploy_run.outcome == "failed"
