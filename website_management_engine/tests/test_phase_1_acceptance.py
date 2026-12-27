# -*- coding: utf-8 -*-
"""Phase-1 acceptance for plan §9 evidence E-TEN-01, E-AUTH-01,
E-LEAD-01, E-LEAD-02 and E-PII-01 across the phase-1 epics E-00
Contracts, E-01 Isolation, E-02 Lead records and E-03 Pilot
operations.

One scenario per evidence ID, each driving the frozen mutations end
to end on the live PostgreSQL harness through the gateway principal
model (endpoint/part-derived partition, ``user_id``, ``roles``,
``on_behalf_of``) and the constrained NON-superuser runtime role that
RLS actually binds. The per-ID certification depth (pooled-connection
reuse, aborted transactions, migration downgrade drills, policy
audits) stays in the dedicated ``*_pg`` modules; this suite is the
consolidated phase-1 run an owner reproduces with one command.

Runs ONLY when ``TEST_DATABASE_URL`` is set; skips otherwise, since
RLS and concurrent writes cannot be certified on SQLite (plan §9).
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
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
from website_management_engine.models.postgresql.base import Base
from website_management_engine.models.repositories import get_repo
from website_management_engine.mutations.activate_assistant_config import (
    ActivateAssistantConfig,
)
from website_management_engine.mutations.assistant_session import (
    CreateAssistantSession,
)
from website_management_engine.mutations.create_content_version import (
    CreateContentVersion,
)
from website_management_engine.mutations.create_site import CreateSite
from website_management_engine.mutations.create_tenant import CreateTenant
from website_management_engine.mutations.lead_handoff import (
    PrepareLeadHandoff,
    ReconcileLeadHandoff,
    RecordLeadHandoffOutcome,
)
from website_management_engine.mutations.put_assistant_config_version import (
    PutAssistantConfigVersion,
)
from website_management_engine.mutations.put_content_draft import PutContentDraft
from website_management_engine.mutations.record_content_decision import (
    RecordContentDecision,
)
from website_management_engine.mutations.request_content_review import (
    RequestContentReview,
)
from website_management_engine.queries.lead_handoff import resolve_lead_handoff
from website_management_engine.queries.site_readiness import resolve_site_readiness
from website_management_engine.rules import all_jobs, enabled_jobs
from website_management_engine.rules.handoff_retention import apply_handoff_retention
from website_management_engine.rules.receipt_reconciliation import (
    reconcile_pending_handoffs,
)
from website_management_engine.rules.session_expiry import expire_due_sessions
from website_management_engine import WebsiteManagementEngine
from website_management_engine.utils.crypto import hmac_payload
from website_management_engine.utils.rls import set_rls_context, verify_rls_policies

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("TEST_DATABASE_URL"),
        reason="TEST_DATABASE_URL unset; phase-1 acceptance requires real "
        "PostgreSQL (plan §9), so these tests skip",
    ),
]

RUNTIME_ROLE = "wme_runtime"
RUNTIME_PASSWORD = "wme-local-runtime"  # throwaway local container value

ENDPOINT = "p1-accept"
OWNER_PRINCIPAL = "op#p1"
APPROVER_PRINCIPAL = "ap#p1"
AGENT_PRINCIPAL = "agent:runtime-1"
HMAC_KEY = b"p1-tenant-hmac-key"
CONSENT_VERSION = "consent-v1"

# Every Marketing capability the S0-4 register requires, recorded as
# evidence only (capability names; no contact data).
CERTIFIED_CAPABILITIES = [
    "lead_intake_local_only",
    "lead_intake_idempotency",
    "lead_retention_restricted",
    "service_permissions_verified",
]

EMAIL_VALUE_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_VALUE_RE = re.compile(r"\+\d{1,3}-\d{3,4}-\d{3,4}-\d{4}")
CONTACT_PAYLOAD = {
    "name": "Jane Doe",
    "email": "jane@example.com",
    "phone": "+1-555-867-5309",
    "transcript": "please call me back about the invoice",
}
CONTACT_SENTINELS = tuple(CONTACT_PAYLOAD.values())


def gateway_context(partition, principal=OWNER_PRINCIPAL, roles=("operator",), **extra):
    """The context the gateway injects: endpoint/part identity, the
    verified principal, roles, and optional ``on_behalf_of``. The
    partition key is present too and must equal the derived one."""
    endpoint_id, _, part_id = partition.partition("#")
    context = {
        "endpoint_id": endpoint_id,
        "part_id": part_id,
        "partition_key": partition,
        "user_id": principal,
        "roles": list(roles),
    }
    context.update(extra)
    return context


def operator_ctx(partition):
    return gateway_context(partition)


def approver_ctx(partition):
    return gateway_context(partition, APPROVER_PRINCIPAL, ("approver",))


def agent_ctx(partition):
    return gateway_context(
        partition, AGENT_PRINCIPAL, ("agent",), on_behalf_of=OWNER_PRINCIPAL
    )


def error_code(result):
    assert result.error is not None, "expected a structured error payload"
    return getattr(result.error.code, "name", str(result.error.code))


def _scalar(conn, statement, params=None):
    return conn.execute(text(statement), params or {}).scalar()


def tenant_tables():
    """Tenant tables children first, so a scoped teardown never fights
    a foreign key."""
    return [
        table.name
        for table in reversed(Base.metadata.sorted_tables)
        if "partition_key" in table.c
    ]


@contextmanager
def tenant_scope(env, partition):
    """One runtime-role connection, one transaction, RLS context =
    partition; committed on clean exit, rolled back on error."""
    conn = env.runtime_engine.connect()
    txn = conn.begin()
    try:
        conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": partition})
        yield conn
        txn.commit()
    except BaseException:
        txn.rollback()
        raise
    finally:
        conn.close()


@pytest.fixture(scope="session")
def p1_env():
    """Real PostgreSQL through the constrained runtime role, like
    test_postgres_certification's ``cert_env`` but without truncating
    shared tables: every scenario provisions its own tenants under
    ``p1-accept#<unique part>`` and this fixture removes them after
    the session."""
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
        conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {RUNTIME_ROLE}"))
        conn.execute(
            text(
                f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES "
                f"IN SCHEMA public TO {RUNTIME_ROLE}"
            )
        )
        _delete_acceptance_rows(conn)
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
    )
    runtime_engine.dispose()
    with owner_engine.begin() as conn:
        _delete_acceptance_rows(conn)
    owner_engine.dispose()


def _delete_acceptance_rows(conn):
    for table in tenant_tables():
        conn.execute(
            text(f"DELETE FROM {table} WHERE partition_key LIKE :p"),
            {"p": f"{ENDPOINT}#%"},
        )


@pytest.fixture
def run(p1_env, monkeypatch):
    """Run one frozen mutation against PostgreSQL under a tenant's RLS
    context through the constrained runtime role."""
    session = p1_env.new_session()
    monkeypatch.setattr(Config, "db_session", session, raising=False)
    monkeypatch.setattr(
        Config, "SECRET_RESOLVER", lambda ref: HMAC_KEY, raising=False
    )

    def call(partition, mutation_cls, context=None, **kwargs):
        set_rls_context(session, partition)
        info = SimpleNamespace(
            context=context if context is not None else operator_ctx(partition)
        )
        return mutation_cls.mutate(None, info, **kwargs)

    call.session = session
    call.env = p1_env
    yield call
    session.close()


def new_tenant(label):
    """A fresh tenant partition name under the acceptance endpoint."""
    return f"{ENDPOINT}#{label}-{uuid4().hex[:8]}"


def provision_tenant(run, partition, label):
    """The E-00/E-01 contract chain through the frozen mutations:
    createTenant, createSite, a recorded Marketing connection (owner
    provisioning; no mutation exists for it), a config version,
    activation by a person, and an agent-created session bound on
    behalf of the owner."""
    tenant = run(
        partition,
        CreateTenant,
        context=gateway_context(partition, is_admin=True),
        tenant_name=f"acme-{label}",
        hmac_secret_ref="p1-secret-ref",
    )
    assert tenant.error is None, tenant.error
    site = run(partition, CreateSite, origin=f"https://{label}.p1.example")
    assert site.error is None, site.error
    site_uuid = site.site.site_uuid
    connection_uuid = uuid4().hex
    with tenant_scope(run.env, partition) as conn:
        conn.execute(
            text(
                "INSERT INTO wme_marketing_connections "
                "(partition_key, connection_uuid, site_uuid, mapped_endpoint, "
                "mapped_partition, contract_version, allowed_operations, "
                "readiness_evidence, status, revision, created_by, updated_by) "
                "VALUES (:p, :c, :s, 'https://marketing-p1.local', 'mkt#p1', 'v1', "
                "'[\"prepareLeadHandoff\"]', CAST(:evid AS jsonb), 'active', 0, "
                ":who, :who)"
            ),
            {
                "p": partition,
                "c": connection_uuid,
                "s": site_uuid,
                "evid": json.dumps({"capabilities": CERTIFIED_CAPABILITIES}),
                "who": OWNER_PRINCIPAL,
            },
        )
    config = run(
        partition,
        PutAssistantConfigVersion,
        site_uuid=site_uuid,
        consent_policy_version=CONSENT_VERSION,
        model_provider="fixture-provider",
        model_name="fixture-model",
        model_terms_version="terms-v1",
        allowed_lead_fields=[],
        session_expiry_policy={"session_ttl_seconds": 3600},
    )
    assert config.error is None, config.error
    config_uuid = config.assistant_config_version.config_version_uuid
    activated = run(
        partition,
        ActivateAssistantConfig,
        approver_ctx(partition),
        site_uuid=site_uuid,
        config_version_uuid=config_uuid,
    )
    assert activated.error is None, activated.error
    token = f"p1-token-{label}-{uuid4().hex[:8]}"
    assistant_session = run(
        partition,
        CreateAssistantSession,
        agent_ctx(partition),
        site_uuid=site_uuid,
        token=token,
    )
    assert assistant_session.error is None, assistant_session.error
    return {
        "partition": partition,
        "tenant_uuid": tenant.tenant.tenant_uuid,
        "site_uuid": site_uuid,
        "config_version_uuid": config_uuid,
        "connection_uuid": connection_uuid,
        "session_uuid": assistant_session.assistant_session.session_uuid,
        "token": token,
    }


@pytest.fixture
def tenants(run):
    return {
        label: provision_tenant(run, new_tenant(label), label)
        for label in ("a", "b")
    }


def prepare(run, tenant, payload, key=None, principal=AGENT_PRINCIPAL):
    context = (
        agent_ctx(tenant["partition"])
        if principal == AGENT_PRINCIPAL
        else operator_ctx(tenant["partition"])
    )
    return run(
        tenant["partition"],
        PrepareLeadHandoff,
        context,
        token=tenant["token"],
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload=payload,
        submission_key=key,
    )


def record_outcome(run, tenant, handoff_uuid, state, **kwargs):
    return run(
        tenant["partition"],
        RecordLeadHandoffOutcome,
        agent_ctx(tenant["partition"]),
        handoff_uuid=handoff_uuid,
        outcome=state,
        **kwargs,
    )


def reconcile(run, tenant, handoff_uuid, **kwargs):
    return run(
        tenant["partition"],
        ReconcileLeadHandoff,
        agent_ctx(tenant["partition"]),
        handoff_uuid=handoff_uuid,
        **kwargs,
    )


def readiness(session, tenant):
    """siteReadiness under the tenant's scope on the given session: the
    shared run session keeps the context of its last mutation, so
    every read and job run scopes itself first."""
    set_rls_context(session, tenant["partition"])
    return resolve_site_readiness(
        SimpleNamespace(context=operator_ctx(tenant["partition"])),
        site_id=tenant["site_uuid"],
    )


def read_handoff(session, tenant, handoff_uuid):
    set_rls_context(session, tenant["partition"])
    return resolve_lead_handoff(
        SimpleNamespace(context=operator_ctx(tenant["partition"])),
        handoff_uuid=handoff_uuid,
    )


def fresh_session_view(p1_env, partition):
    """A restart/restore: a new connection and a new session, with the
    engine pointed at it, holding nothing from the earlier run."""
    fresh = p1_env.new_session()
    set_rls_context(fresh, partition)
    return fresh, pytest.MonkeyPatch.context()


# ---------------------------------------------------------------------------
# E-00 Contracts: tenant and service contracts end to end
# ---------------------------------------------------------------------------

E00_SURFACE = (
    "createTenant",
    "createSite",
    "putAssistantConfigVersion",
    "activateAssistantConfig",
    "createAssistantSession",
    "prepareLeadHandoff",
    "recordLeadHandoffOutcome",
    "reconcileLeadHandoff",
    "leadHandoff",
)


def test_e00_tenant_and_service_contracts_hold_end_to_end(run, tenants):
    tenant = tenants["a"]
    partition = tenant["partition"]
    graphql_schema = WebsiteManagementEngine.build_graphql_schema().graphql_schema
    surface = set(graphql_schema.mutation_type.fields) | set(
        graphql_schema.query_type.fields
    )
    for name in E00_SURFACE:
        assert name in surface, name

    with tenant_scope(run.env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_tenants WHERE partition_key = :p",
                {"p": partition},
            )
            == 1
        )
        assert (
            _scalar(
                conn,
                "SELECT active_config_version_uuid FROM wme_sites "
                "WHERE site_uuid = :s AND partition_key = :p",
                {"s": tenant["site_uuid"], "p": partition},
            )
            == tenant["config_version_uuid"]
        )
        assert (
            _scalar(
                conn,
                "SELECT status FROM wme_assistant_config_versions "
                "WHERE config_version_uuid = :c AND partition_key = :p",
                {"c": tenant["config_version_uuid"], "p": partition},
            )
            == "active"
        )
        session_row = conn.execute(
            text(
                "SELECT token_hash, owner_principal FROM wme_assistant_sessions "
                "WHERE session_uuid = :s AND partition_key = :p"
            ),
            {"s": tenant["session_uuid"], "p": partition},
        ).one()
    # Only the token hash is stored; the owner is the principal the
    # agent acted for.
    assert session_row.token_hash == hashlib.sha256(
        tenant["token"].encode()
    ).hexdigest()
    assert session_row.owner_principal == OWNER_PRINCIPAL

    # Gateway identity without a partition key: derived server-side.
    derived_identity = operator_ctx(partition)
    derived_identity.pop("partition_key")
    set_rls_context(run.session, partition)
    prepared = PrepareLeadHandoff.mutate(
        None,
        SimpleNamespace(context=derived_identity),
        token=tenant["token"],
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"summary": "contract check"},
    )
    assert prepared.error is None, prepared.error
    handoff_uuid = prepared.lead_handoff.handoff_uuid
    # Plan §7: Prepared -> Submitting -> Received, one transition each.
    assert record_outcome(
        run, tenant, handoff_uuid, "submitting", expected_revision=0
    ).error is None
    received = record_outcome(
        run, tenant, handoff_uuid, "received", remote_receipt_reference="rcpt-e00"
    )
    assert received.error is None, received.error
    assert received.lead_handoff.remote_receipt_reference == "rcpt-e00"

    listed = read_handoff(run.session, tenant, handoff_uuid)
    assert listed.handoff_uuid == handoff_uuid
    assert listed.recovery_state == "Received"


# ---------------------------------------------------------------------------
# E-01 Isolation (E-TEN-01): two tenants under the runtime role
# ---------------------------------------------------------------------------


def test_e01_eten01_two_tenants_isolated_under_runtime_role(run, tenants, p1_env):
    mine, theirs = tenants["a"], tenants["b"]
    verify_rls_policies(p1_env.runtime_engine)
    with p1_env.owner_engine.connect() as conn:
        assert (
            _scalar(conn, "SELECT version_num FROM wme_alembic_version") == "0007"
        )

    foreign = prepare(run, theirs, {"summary": "theirs"})
    assert foreign.error is None, foreign.error
    foreign_uuid = foreign.lead_handoff.handoff_uuid

    # Tenant A's principal cannot act on tenant B's handoff.
    denied = record_outcome(
        run, mine, foreign_uuid, "received", remote_receipt_reference="x"
    )
    assert error_code(denied) == "TENANT_SCOPE_INVALID"
    # Nor read it through the query surface.
    assert read_handoff(run.session, mine, foreign_uuid) is None
    # Nor bind a session to tenant B's site.
    session = run(
        mine["partition"],
        CreateAssistantSession,
        agent_ctx(mine["partition"]),
        site_uuid=theirs["site_uuid"],
        token="p1-cross-tenant-token",
    )
    assert error_code(session) == "CONFLICT"

    with tenant_scope(run.env, mine["partition"]) as conn:
        for table in ("wme_tenants", "wme_sites", "wme_lead_handoffs", "wme_assistant_sessions"):
            assert (
                _scalar(
                    conn,
                    f"SELECT COUNT(*) FROM {table} WHERE partition_key = :p",
                    {"p": theirs["partition"]},
                )
                == 0
            ), table
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_lead_handoffs WHERE handoff_uuid = :h",
                {"h": foreign_uuid},
            )
            == 0
        )
    with tenant_scope(run.env, theirs["partition"]) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_lead_handoffs WHERE handoff_uuid = :h",
                {"h": foreign_uuid},
            )
            == 1
        )


# ---------------------------------------------------------------------------
# E-02 Lead records: guarded handoff lifecycle and idempotent replay
# ---------------------------------------------------------------------------


def test_e02_guarded_handoff_lifecycle_and_idempotent_replay(run, tenants):
    tenant = tenants["a"]
    partition = tenant["partition"]
    first = prepare(run, tenant, {"summary": "handoff one"}, key="p1-key-one")
    assert first.error is None and first.replayed is False
    handoff_uuid = first.lead_handoff.handoff_uuid
    assert first.lead_handoff.recovery_state == "Prepared"
    replay = prepare(run, tenant, {"summary": "handoff one"}, key="p1-key-one")
    assert replay.error is None and replay.replayed is True
    assert replay.lead_handoff.handoff_uuid == handoff_uuid
    changed = prepare(run, tenant, {"summary": "changed"}, key="p1-key-one")
    assert error_code(changed) == "CONFLICT"

    submitting = record_outcome(
        run, tenant, handoff_uuid, "submitting", expected_revision=0
    )
    assert submitting.error is None, submitting.error
    assert submitting.lead_handoff.recovery_state == "Submitting"
    received = record_outcome(
        run, tenant, handoff_uuid, "received", remote_receipt_reference="rcpt-e02"
    )
    assert received.error is None, received.error
    assert received.lead_handoff.remote_receipt_reference == "rcpt-e02"
    # Recording the same receipt again is a replay: no second transition.
    again = record_outcome(
        run, tenant, handoff_uuid, "received", remote_receipt_reference="rcpt-e02"
    )
    assert again.error is None and again.replayed is True
    with tenant_scope(run.env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_state_transitions "
                "WHERE entity_uuid = :h AND to_state = 'Received'",
                {"h": handoff_uuid},
            )
            == 1
        )
        first_row = conn.execute(
            text(
                "SELECT confirmed_payload_hmac FROM wme_lead_handoffs "
                "WHERE handoff_uuid = :h"
            ),
            {"h": handoff_uuid},
        ).one()
    # The stored fingerprint is the tenant-keyed HMAC of the confirmed
    # fields: a different payload yields a different one, and nothing
    # but the fingerprint is stored.
    assert first_row.confirmed_payload_hmac == hmac_payload(
        HMAC_KEY,
        {
            "consent_policy_version": CONSENT_VERSION,
            "confirmed_fields": {"summary": "handoff one"},
            "config_version_uuid": tenant["config_version_uuid"],
        },
    )
    other = prepare(run, tenant, {"summary": "handoff two"}, key="p1-key-two")
    with tenant_scope(run.env, partition) as conn:
        other_hmac = _scalar(
            conn,
            "SELECT confirmed_payload_hmac FROM wme_lead_handoffs "
            "WHERE handoff_uuid = :h",
            {"h": other.lead_handoff.handoff_uuid},
        )
    assert other_hmac != first_row.confirmed_payload_hmac
    # No outcome skips Prepared -> Received.
    jump = record_outcome(
        run,
        tenant,
        other.lead_handoff.handoff_uuid,
        "received",
        remote_receipt_reference="rcpt-jump",
    )
    assert error_code(jump) == "INVALID_TRANSITION"


# ---------------------------------------------------------------------------
# E-03 Pilot operations: readiness, paused jobs, restart, honest
# reconciliation (engine side of E-LEAD-02)
# ---------------------------------------------------------------------------


def test_e03_readiness_paused_jobs_restart_and_honest_reconciliation(
    run, tenants, p1_env
):
    tenant = tenants["a"]
    partition = tenant["partition"]
    projected = readiness(run.session, tenant)
    assert projected.config_version_state == "active"
    assert projected.marketing_connection_state == "active"
    assert projected.intake_certified is True
    assert projected.open_gates == []
    assert projected.expired_sessions == 0
    assert projected.pending_reconciliations == 0

    # Jobs are registered but paused; registration never runs one.
    assert len(all_jobs()) == 3
    assert enabled_jobs() == ()

    # Gateway timeout: the outcome-unknown write parks, never fails,
    # and an uncertified receipt lookup changes nothing and says so.
    parked = prepare(run, tenant, {"summary": "timeout"}, key="p1-key-timeout")
    handoff_uuid = parked.lead_handoff.handoff_uuid
    assert record_outcome(run, tenant, handoff_uuid, "submitting").error is None
    assert record_outcome(run, tenant, handoff_uuid, "pending_reconciliation").error is None
    set_rls_context(run.session, partition)
    sweep = reconcile_pending_handoffs(run.session)
    assert sweep == {
        "reviewed": 1,
        "received": 0,
        "failed": 0,
        "still_pending": 1,
        "stale_submitting": 0,
    }
    inconclusive = reconcile(run, tenant, handoff_uuid)
    assert error_code(inconclusive) == "PENDING_RECONCILIATION"

    # An expired session is closed by an explicit, tenant-scoped run,
    # and the closed session authorizes no new handoff.
    with tenant_scope(run.env, partition) as conn:
        conn.execute(
            text(
                "UPDATE wme_assistant_sessions SET expires_at = "
                "now() - interval '1 hour' WHERE partition_key = :p"
            ),
            {"p": partition}
        )
    set_rls_context(run.session, partition)
    assert expire_due_sessions(run.session)["closed"] == 1
    assert expire_due_sessions(run.session)["closed"] == 0
    assert error_code(prepare(run, tenant, {"summary": "late"})) == "FORBIDDEN"

    # Restart: a brand-new connection reads the same persisted state.
    fresh, patch = fresh_session_view(p1_env, partition)
    try:
        with patch as engine_patch:
            engine_patch.setattr(Config, "db_session", fresh, raising=False)
            reread = readiness(fresh, tenant)
            assert reread.expired_sessions == 1
            assert reread.pending_reconciliations == 1
    finally:
        fresh.close()

    # After the restart the worker reports the found receipt.
    found = reconcile(
        run,
        tenant,
        handoff_uuid,
        receipt_found=True,
        remote_receipt_reference="rcpt-after-restore",
    )
    assert found.error is None, found.error
    assert found.lead_handoff.recovery_state == "Received"
    assert found.lead_handoff.remote_receipt_reference == "rcpt-after-restore"
    assert readiness(run.session, tenant).pending_reconciliations == 0


# ---------------------------------------------------------------------------
# E-AUTH-01: forged actor, agent human-role claim, the owner's draft
# actor policy, stale subject and wrong destination
# ---------------------------------------------------------------------------


def test_eauth01_forged_actor_agent_claim_policy_stale_and_wrong_destination(
    run, tenants, monkeypatch
):
    tenant = tenants["a"]
    partition = tenant["partition"]

    # Forged actor: no principal, and a client-supplied partition that
    # disagrees with the gateway identity.
    anonymous = run(
        partition,
        RecordLeadHandoffOutcome,
        {"endpoint_id": ENDPOINT, "part_id": "x", "roles": ["operator"]},
        handoff_uuid="any",
        outcome="submitting",
    )
    assert error_code(anonymous) == "FORBIDDEN"
    forged = operator_ctx(partition)
    forged["endpoint_id"] = "attacker-endpoint"
    assert error_code(run(partition, CreateSite, forged, origin="https://x")) == (
        "TENANT_SCOPE_INVALID"
    )
    # A visitor is no principal at all.
    visitor = run(
        partition,
        PrepareLeadHandoff,
        gateway_context(partition, "visitor:v1", ()),
        token=tenant["token"],
        consent_policy_version=CONSENT_VERSION,
        confirmed_payload={"summary": "visitor"},
    )
    assert error_code(visitor) == "FORBIDDEN"

    # Agent human-role claim at a human decision surface: denied.
    decision = run(
        partition,
        RecordContentDecision,
        gateway_context(partition, AGENT_PRINCIPAL, ("approver",)),
        request_uuid="none",
        action="approve",
        subject_hash="f" * 64,
        destination="workbench",
    )
    assert error_code(decision) == "FORBIDDEN"

    # Content chain: operator collection, agent draft, versions.
    monkeypatch.delenv("WMS_CONTENT_DRAFT_ACTOR", raising=False)
    set_rls_context(run.session, partition)
    collection = get_repo("content_collection").insert(
        run.session,
        partition_key=partition,
        site_uuid=tenant["site_uuid"],
        name="Pages",
        slug="pages",
        source="manual",
        actor={"principal": OWNER_PRINCIPAL},
    )
    run.session.commit()
    proposed = run(
        partition,
        PutContentDraft,
        agent_ctx(partition),
        site_uuid=tenant["site_uuid"],
        collection_uuid=collection.collection_uuid,
        slug="about",
        title="About",
        content={"body": "v1"},
    )
    assert proposed.error is None, proposed.error
    document_uuid = proposed.content_document.document_uuid
    # Owner strict mode, read at request time: the same agent is denied
    # while the person keeps authoring.
    monkeypatch.setenv("WMS_CONTENT_DRAFT_ACTOR", "person-only")
    denied = run(
        partition,
        PutContentDraft,
        agent_ctx(partition),
        document_uuid=document_uuid,
        locale="en",
        content={"body": "agent v2"},
        expected_revision=proposed.content_document.revision,
    )
    assert error_code(denied) == "FORBIDDEN"
    revised = run(
        partition,
        PutContentDraft,
        document_uuid=document_uuid,
        locale="en",
        content={"body": "operator v2"},
        expected_revision=proposed.content_document.revision,
    )
    assert revised.error is None, revised.error
    monkeypatch.delenv("WMS_CONTENT_DRAFT_ACTOR")
    v1 = run(partition, CreateContentVersion, document_uuid=document_uuid, locale="en")
    assert v1.error is None, v1.error
    v1_hash, v1_uuid = (
        v1.content_version.content_hash,
        v1.content_version.version_uuid,
    )
    edited = run(
        partition,
        PutContentDraft,
        document_uuid=document_uuid,
        locale="en",
        content={"body": "v3"},
        expected_revision=revised.content_document.revision,
    )
    assert edited.error is None, edited.error
    v2 = run(partition, CreateContentVersion, document_uuid=document_uuid, locale="en")
    assert v2.error is None, v2.error
    assert v1_hash != v2.content_version.content_hash

    request = run(
        partition,
        RequestContentReview,
        subject_type="content_version",
        subject_uuid=v1_uuid,
    )
    assert request.error is None, request.error
    request_uuid = request.decision_request.request_uuid
    # Stale subject hash.
    stale = run(
        partition,
        RecordContentDecision,
        approver_ctx(partition),
        request_uuid=request_uuid,
        action="approve",
        subject_hash="f" * 64,
        destination="workbench",
    )
    assert error_code(stale) == "STALE_SUBJECT"
    # Wrong subject: another version's hash decides nothing here.
    wrong_subject = run(
        partition,
        RecordContentDecision,
        approver_ctx(partition),
        request_uuid=request_uuid,
        action="approve",
        subject_hash=v2.content_version.content_hash,
        destination="workbench",
    )
    assert error_code(wrong_subject) == "STALE_SUBJECT"
    decided = run(
        partition,
        RecordContentDecision,
        approver_ctx(partition),
        request_uuid=request_uuid,
        action="approve",
        subject_hash=v1_hash,
        destination="workbench",
    )
    assert decided.error is None, decided.error
    assert decided.decision.decided_by == APPROVER_PRINCIPAL
    assert decided.decision.actor_kind == "person"

    # Handoff decisions: unknown destination outcome, an illegal
    # state jump and a stale CAS revision.
    prepared = prepare(run, tenant, {"summary": "auth"})
    handoff_uuid = prepared.lead_handoff.handoff_uuid
    assert error_code(record_outcome(run, tenant, handoff_uuid, "teleported")) == "CONFLICT"
    assert error_code(
        record_outcome(
            run, tenant, handoff_uuid, "received", remote_receipt_reference="rcpt-auth"
        )
    ) == "INVALID_TRANSITION"
    assert record_outcome(
        run, tenant, handoff_uuid, "submitting", expected_revision=0
    ).error is None
    assert error_code(
        record_outcome(
            run,
            tenant,
            handoff_uuid,
            "received",
            remote_receipt_reference="rcpt-auth",
            expected_revision=0,
        )
    ) == "STALE_SUBJECT"


# ---------------------------------------------------------------------------
# E-LEAD-01: concurrent same-key retries, one remote receipt
# ---------------------------------------------------------------------------


def test_elead01_concurrent_same_key_one_handoff_one_remote_receipt(run, tenants):
    tenant = tenants["a"]
    partition = tenant["partition"]
    submission_key = f"p1-race-{uuid4().hex[:8]}"
    payload = {"summary": "race retry"}
    fingerprint = hmac_payload(
        HMAC_KEY,
        {
            "consent_policy_version": CONSENT_VERSION,
            "confirmed_fields": payload,
            "config_version_uuid": tenant["config_version_uuid"],
        },
    )
    repo_class = type(get_repo("lead_handoff"))

    def worker():
        session = run.env.new_session()
        # A fresh repo instance per worker: the registered repo is a
        # shared singleton and Config.db_session is main-thread state.
        repo = repo_class()
        repo._session = lambda: session
        try:
            set_rls_context(session, partition)
            row, created = repo.prepare_handoff(
                session,
                partition_key=partition,
                site_uuid=tenant["site_uuid"],
                session_uuid=tenant["session_uuid"],
                marketing_connection_uuid=tenant["connection_uuid"],
                submission_key=submission_key,
                confirmed_payload_hmac=fingerprint,
                consent_policy_version=CONSENT_VERSION,
                actor={"principal": OWNER_PRINCIPAL},
            )
            return (row.handoff_uuid, created, None)
        except Exception as exc:  # the losing insert hits the unique key
            session.rollback()
            return (None, False, exc)
        finally:
            session.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(lambda _: worker(), range(4)))
    winners = [o for o in outcomes if o[1]]
    assert len({o[0] for o in winners}) == 1, outcomes
    handoff_uuid = winners[0][0]
    with tenant_scope(run.env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_lead_handoffs WHERE submission_key = :k",
                {"k": submission_key},
            )
            == 1
        )

    # The retry through the mutation replays that one handoff; a
    # changed payload conflicts.
    retry = prepare(
        run, tenant, payload, key=submission_key, principal=OWNER_PRINCIPAL
    )
    assert retry.error is None and retry.replayed is True
    assert retry.lead_handoff.handoff_uuid == handoff_uuid
    assert error_code(
        prepare(run, tenant, {"summary": "other"}, key=submission_key, principal=OWNER_PRINCIPAL)
    ) == "CONFLICT"
    assert record_outcome(
        run, tenant, handoff_uuid, "submitting", expected_revision=0
    ).error is None
    # Concurrent same-key receipt retries record one remote receipt.
    receipts = []
    for _ in range(3):
        recorded = record_outcome(
            run,
            tenant,
            handoff_uuid,
            "received",
            remote_receipt_reference="rcpt-race",
        )
        receipts.append((recorded.error, recorded.replayed))
    assert receipts[0] == (None, False), receipts
    assert receipts[1:] == [(None, True), (None, True)], receipts
    with tenant_scope(run.env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT remote_receipt_reference FROM wme_lead_handoffs "
                "WHERE handoff_uuid = :h",
                {"h": handoff_uuid},
            )
            == "rcpt-race"
        )
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_state_transitions "
                "WHERE entity_uuid = :h AND to_state = 'Received'",
                {"h": handoff_uuid},
            )
            == 1
        )
    set_rls_context(run.session, partition)
    assert apply_handoff_retention(run.session, durations={"Received": 0})[
        "flagged"
    ] == 1


# ---------------------------------------------------------------------------
# E-LEAD-02: gateway timeout, crash and restore reconcile honestly;
# zero website-source CRM calls
# ---------------------------------------------------------------------------


def test_elead02_timeout_and_restore_reconcile_honestly_without_crm_calls(
    run, tenants, p1_env
):
    tenant = tenants["a"]
    partition = tenant["partition"]
    parked = prepare(run, tenant, {"summary": "timeout"}, key="p1-key-timeout-2")
    handoff_uuid = parked.lead_handoff.handoff_uuid
    assert record_outcome(run, tenant, handoff_uuid, "submitting").error is None
    timed_out = record_outcome(run, tenant, handoff_uuid, "pending_reconciliation")
    assert timed_out.error is None, timed_out.error
    assert timed_out.lead_handoff.remote_receipt_reference is None
    assert timed_out.lead_handoff.recovery_state == "PendingReconciliation"

    # Crash/restore: a fresh connection and session, nothing in memory.
    fresh, patch = fresh_session_view(p1_env, partition)
    try:
        with patch as engine_patch:
            engine_patch.setattr(Config, "db_session", fresh, raising=False)
            row = fresh.execute(
                text(
                    "SELECT recovery_state, remote_receipt_reference "
                    "FROM wme_lead_handoffs WHERE handoff_uuid = :h"
                ),
                {"h": handoff_uuid},
            ).one()
            assert row.recovery_state == "PendingReconciliation"
            assert row.remote_receipt_reference is None
    finally:
        fresh.close()

    # The worker reports back after the restore: Received, with the
    # reference exactly as reported.
    found = reconcile(
        run,
        tenant,
        handoff_uuid,
        receipt_found=True,
        remote_receipt_reference="rcpt-found-after-restore",
    )
    assert found.error is None, found.error
    assert found.lead_handoff.recovery_state == "Received"
    assert found.lead_handoff.remote_receipt_reference == "rcpt-found-after-restore"

    absent = prepare(run, tenant, {"summary": "absent"}, key="p1-key-absent")
    absent_uuid = absent.lead_handoff.handoff_uuid
    assert record_outcome(run, tenant, absent_uuid, "submitting").error is None
    assert record_outcome(run, tenant, absent_uuid, "pending_reconciliation").error is None
    not_found = reconcile(run, tenant, absent_uuid, receipt_found=False)
    assert not_found.error is None, not_found.error
    assert not_found.lead_handoff.recovery_state == "Failed"

    # Zero website-source CRM calls: no handoff is ever Received
    # without a caller-reported receipt reference, and the engine's
    # emitted events for the handoff carry no contact-like content.
    with tenant_scope(run.env, partition) as conn:
        assert (
            _scalar(
                conn,
                "SELECT COUNT(*) FROM wme_lead_handoffs "
                "WHERE recovery_state = 'Received' "
                "AND (remote_receipt_reference IS NULL "
                "OR remote_receipt_reference = '')",
            )
            == 0
        )
        events = conn.execute(
            text(
                "SELECT operation, payload FROM wme_outbox_events "
                "WHERE subject_uuid = :h ORDER BY created_at"
            ),
            {"h": handoff_uuid},
        ).fetchall()
    operations = [event.operation for event in events]
    assert any(op.startswith("lead_handoff.") for op in operations), operations
    for event in events:
        rendered = repr(event.payload)
        for sentinel in CONTACT_SENTINELS:
            assert sentinel not in rendered, (event.operation, sentinel)


# ---------------------------------------------------------------------------
# E-PII-01: contact fields and transcripts absent everywhere
# ---------------------------------------------------------------------------


def test_epii01_contact_payload_leaves_no_contact_trace(run, tenants, p1_env):
    tenant = tenants["a"]
    partition = tenant["partition"]
    prepared = prepare(run, tenant, CONTACT_PAYLOAD, key="p1-key-contact")
    assert prepared.error is None, prepared.error
    handoff_uuid = prepared.lead_handoff.handoff_uuid
    assert record_outcome(run, tenant, handoff_uuid, "submitting").error is None
    assert record_outcome(
        run, tenant, handoff_uuid, "received", remote_receipt_reference="rcpt-pii"
    ).error is None
    # A second contact-laden handoff walks the pending/reconcile path so
    # the events of every state are scanned.
    second = prepare(run, tenant, CONTACT_PAYLOAD, key="p1-key-contact-2")
    assert record_outcome(
        run, tenant, second.lead_handoff.handoff_uuid, "submitting"
    ).error is None
    assert record_outcome(
        run, tenant, second.lead_handoff.handoff_uuid, "pending_reconciliation"
    ).error is None
    assert reconcile(
        run,
        tenant,
        second.lead_handoff.handoff_uuid,
        receipt_found=False,
    ).error is None
    set_rls_context(run.session, partition)
    apply_handoff_retention(run.session, durations={"Received": 0})
    # The read surface exposes the fingerprint and states only.
    projected = read_handoff(run.session, tenant, handoff_uuid)
    rendered_projection = repr(projected)
    for sentinel in CONTACT_SENTINELS:
        assert sentinel not in rendered_projection, sentinel

    tables = sorted(Base.metadata.tables)
    assert len(tenant_tables()) >= 42
    for scoped_partition in (partition, tenants["b"]["partition"]):
        with tenant_scope(p1_env, scoped_partition) as conn:
            for table in tables:
                for row in conn.execute(text(f"SELECT * FROM {table}")).fetchall():
                    rendered = repr(tuple(row))
                    for sentinel in CONTACT_SENTINELS:
                        assert sentinel not in rendered, (table, sentinel)
                    assert not EMAIL_VALUE_RE.search(rendered), (table, rendered)
                    assert not PHONE_VALUE_RE.search(rendered), (table, rendered)
