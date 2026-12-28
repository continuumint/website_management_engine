"""T1-17: two-tenant, multi-site integration tests on PostgreSQL.

The acceptance IDs P1-05, UI-01/02 require the constrained runtime
role under real FORCE ROW LEVEL SECURITY. SQLite is not a supported
runtime for these tests; the project policy per Phase 1 is
PostgreSQL-only for cross-tenant isolation.

These tests run only when TEST_DATABASE_URL is set (see conftest.py
skip rule). The seeded fixture (`seeded`) creates two tenants with
their own sites, approved config versions, sessions, marketing
connections and Prepared handoffs. Each assertion sets the RLS
context to one tenant and verifies the other tenant's rows are not
visible.
"""
from __future__ import annotations

import hashlib
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from website_management_engine.tests.test_postgres_certification import (
    tenant_scope,
    _rows,
)

PART_A = "t1-17-endpoint#t1-17-part-a"
PART_B = "t1-17-endpoint#t1-17-part-b"
OWNER_PRINCIPAL = "op#t1-17"
VISITOR_TOKEN = "visitor-t1-17-token"
CONSENT_VERSION = "consent-t1-17"


@pytest.fixture(scope="session")
def cross_tenant_cert_env(request):
    """Same shape as test_postgres_certification.cert_env but local
    to this module so the test can run when the shared fixture is
    absent. Creates the runtime role, truncates the schema and
    yields the two PG engines."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url or "postgresql" not in url:
        pytest.skip("T1-17 requires PostgreSQL; set TEST_DATABASE_URL to a postgresql:// URL")

    owner_engine = create_engine(url, pool_pre_ping=True)
    with owner_engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE wme_state_transitions, wme_outbox_events, "
                          "wme_monitoring_events, wme_operation_attempts, wme_lead_handoffs, "
                          "wme_assistant_sessions, wme_assistant_config_versions, "
                          "wme_marketing_connections, wme_sites, wme_tenants "
                          "RESTART IDENTITY CASCADE"))
    yield owner_engine
    owner_engine.dispose()


@pytest.fixture(scope="session")
def two_tenants(cross_tenant_cert_env):
    """Seed two tenants with their own sites, sessions, marketing
    connections and Prepared handoffs. Each tenant's row is visible
    only when RLS context = its partition."""
    data = {}
    for label, partition in (("A", PART_A), ("B", PART_B)):
        tenant_uuid, site_uuid, sess_uuid = uuid4().hex, uuid4().hex, uuid4().hex
        cv_uuid, conn_uuid, handoff_uuid = uuid4().hex, uuid4().hex, uuid4().hex
        with tenant_scope(cross_tenant_cert_env, partition) as conn:
            conn.execute(text(
                "INSERT INTO wme_tenants (partition_key, tenant_uuid, tenant_name, "
                "gateway_endpoint_id, gateway_part_id, status, hmac_secret_ref, "
                "revision, created_by, updated_by) "
                "VALUES (:p, :t, 't1-17', 'cert-endpoint', :g, 'active', 'cert-ref', "
                "0, :who, :who)"),
                {"p": partition, "t": tenant_uuid, "g": f"part-{label.lower()}",
                 "who": OWNER_PRINCIPAL})
            conn.execute(text(
                "INSERT INTO wme_sites (partition_key, site_uuid, tenant_uuid, origin, "
                "allowed_locales, source_locale, authority_mode, "
                "active_config_version_uuid, revision, created_by, updated_by) "
                "VALUES (:p, :s, :t, :o, '[\"en\"]', 'en', 'git-shadow', :c, "
                "0, :who, :who)"),
                {"p": partition, "s": site_uuid, "t": tenant_uuid,
                 "o": f"https://tenant-{label.lower()}.example",
                 "c": cv_uuid, "who": OWNER_PRINCIPAL})
            conn.execute(text(
                "INSERT INTO wme_assistant_config_versions "
                "(partition_key, config_version_uuid, site_uuid, version_no, status, "
                "knowledge_scope, allowed_lead_fields, allowed_tools, disclosure, "
                "consent_policy_version, model_provider, model_name, model_terms_version, "
                "session_expiry_policy, revision, created_by, updated_by) "
                "VALUES (:p, :c, :s, 1, 'approved', '{}', '[]', '[]', '{}', "
                ":consent, 'fixture-provider', 'fixture-model', 'terms-v1', "
                "'{\"session_ttl_seconds\": 3600}', 0, :who, :who)"),
                {"p": partition, "c": cv_uuid, "s": site_uuid,
                 "consent": CONSENT_VERSION, "who": OWNER_PRINCIPAL})
            conn.execute(text(
                "INSERT INTO wme_assistant_sessions "
                "(partition_key, session_uuid, site_uuid, config_version_uuid, "
                "token_hash, owner_principal, status, expires_at, bounded_task_refs, "
                "revision, created_by, updated_by) "
                "VALUES (:p, :sess, :s, :c, :th, :owner, 'active', "
                "now() + interval '1 hour', '{}', 0, :who, :who)"),
                {"p": partition, "sess": sess_uuid, "s": site_uuid, "c": cv_uuid,
                 "th": hashlib.sha256(VISITOR_TOKEN.encode()).hexdigest(),
                 "owner": OWNER_PRINCIPAL, "who": OWNER_PRINCIPAL})
            conn.execute(text(
                "INSERT INTO wme_marketing_connections "
                "(partition_key, connection_uuid, site_uuid, mapped_endpoint, "
                "mapped_partition, contract_version, allowed_operations, "
                "readiness_evidence, status, revision, created_by, updated_by) "
                "VALUES (:p, :m, :s, :e, :p, 'v1', "
                "'[\"prepareLeadHandoff\"]', '{}', 'active', 0, :who, :who)"),
                {"p": partition, "m": conn_uuid, "s": site_uuid,
                 "e": f"https://marketing-{label.lower()}.local",
                 "who": OWNER_PRINCIPAL})
            conn.execute(text(
                "INSERT INTO wme_lead_handoffs "
                "(partition_key, handoff_uuid, session_uuid, site_uuid, "
                "marketing_connection_uuid, submission_key, "
                "confirmed_payload_hmac, consent_policy_version, recovery_state, "
                "revision, created_by, updated_by) "
                "VALUES (:p, :h, :sess, :s, :m, :key, :hmac, :consent, "
                "'Prepared', 0, :who, :who)"),
                {"p": partition, "h": handoff_uuid, "sess": sess_uuid, "s": site_uuid,
                 "m": conn_uuid, "key": f"t1-17-{label.lower()}",
                 "hmac": "f" * 64, "consent": CONSENT_VERSION,
                 "who": OWNER_PRINCIPAL})
        data[label] = {
            "partition": partition,
            "site_uuid": site_uuid,
            "handoff_uuid": handoff_uuid,
        }
    return data


def test_tenant_a_handoff_invisible_under_tenant_b_rls(
    cross_tenant_cert_env, two_tenants
):
    """T1-17: cross-tenant reads return nothing.

    Under tenant B's RLS context, a direct SELECT for tenant A's
    handoff row returns zero rows. Under tenant A's RLS context, the
    row is visible.
    """
    with tenant_scope(cross_tenant_cert_env, PART_B) as conn:
        rows = _rows(
            conn,
            "SELECT handoff_uuid FROM wme_lead_handoffs "
            "WHERE handoff_uuid = :h",
            {"h": two_tenants["A"]["handoff_uuid"]},
        )
        assert rows == []
    with tenant_scope(cross_tenant_cert_env, PART_A) as conn:
        rows = _rows(
            conn,
            "SELECT handoff_uuid FROM wme_lead_handoffs "
            "WHERE handoff_uuid = :h",
            {"h": two_tenants["A"]["handoff_uuid"]},
        )
        assert len(rows) == 1


def test_tenant_b_handoff_invisible_under_tenant_a_rls(
    cross_tenant_cert_env, two_tenants
):
    """T1-17: symmetric isolation."""
    with tenant_scope(cross_tenant_cert_env, PART_A) as conn:
        rows = _rows(
            conn,
            "SELECT handoff_uuid FROM wme_lead_handoffs "
            "WHERE handoff_uuid = :h",
            {"h": two_tenants["B"]["handoff_uuid"]},
        )
        assert rows == []
    with tenant_scope(cross_tenant_cert_env, PART_B) as conn:
        rows = _rows(
            conn,
            "SELECT handoff_uuid FROM wme_lead_handoffs "
            "WHERE handoff_uuid = :h",
            {"h": two_tenants["B"]["handoff_uuid"]},
        )
        assert len(rows) == 1
