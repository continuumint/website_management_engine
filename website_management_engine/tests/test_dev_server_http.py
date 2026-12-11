# -*- coding: utf-8 -*-
"""Integration test: the dev harness drives the engine's REAL dispatch
over HTTP against a live PostgreSQL container.

Covers the frozen wire contract (POST /graphql, {"query","variables"},
{"data": ...} responses, payload-level guard errors) end to end:

- happy path: createTenant -> createSite -> putAssistantConfigVersion ->
  (marketing-connection gate seeded by the fixture) activateAssistantConfig
  -> createAssistantSession -> prepareLeadHandoff;
- a request without the X-Test-Principal header is denied by the
  engine's own guard (FORBIDDEN), proving the harness does not weaken it;
- an agent principal at a human decision surface (FORBIDDEN);
- a wrong expected_revision on activateAssistantConfig (STALE_SUBJECT);
- a handoff UUID touched from another tenant partition
  (TENANT_SCOPE_INVALID), and the original partition sees no change.

Runs only when TEST_DATABASE_URL names a real PostgreSQL instance with
the alembic chain applied. The harness connects through the dedicated
non-superuser runtime role, so RLS is in force for every request.
"""
from __future__ import annotations

import json
import os
import textwrap
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from website_management_engine import dev_server
from website_management_engine.handlers.config import Config
from website_management_engine.models.postgresql.base import Base

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("TEST_DATABASE_URL"),
        reason="TEST_DATABASE_URL unset; the harness test requires real "
        "PostgreSQL (plan §9), so it skips",
    ),
]

RUNTIME_ROLE = "wme_runtime"
RUNTIME_PASSWORD = "wme-local-runtime"  # throwaway local container value
HMAC_REF = "WME_DEV_HMAC_KEY"

CREATE_TENANT_MUT = textwrap.dedent(
    """
    mutation CreateTenant($tenant_name: String!, $hmac_secret_ref: String!) {
      createTenant(tenantName: $tenant_name, hmacSecretRef: $hmac_secret_ref) {
        tenant { tenantUuid tenantName status }
        replayed
        error { code message }
      }
    }
    """
)
CREATE_SITE_MUT = textwrap.dedent(
    """
    mutation CreateSite($origin: String!) {
      createSite(origin: $origin) {
        site { siteUuid origin revision }
        error { code message }
      }
    }
    """
)
PUT_VERSION_MUT = textwrap.dedent(
    """
    mutation PutVersion($site_uuid: String!, $consent: String!) {
      putAssistantConfigVersion(
        siteUuid: $site_uuid
        consentPolicyVersion: $consent
        modelProvider: "harness-provider"
        modelName: "harness-model"
        modelTermsVersion: "terms-v1"
      ) {
        assistantConfigVersion { configVersionUuid status }
        error { code message }
      }
    }
    """
)
ACTIVATE_MUT = textwrap.dedent(
    """
    mutation Activate($site_uuid: String!, $config_version_uuid: String!, $expected_revision: Int) {
      activateAssistantConfig(
        siteUuid: $site_uuid
        configVersionUuid: $config_version_uuid
        expectedRevision: $expected_revision
      ) {
        site { siteUuid activeConfigVersionUuid revision }
        assistantConfigVersion { configVersionUuid status }
        error { code message }
      }
    }
    """
)
CREATE_SESSION_MUT = textwrap.dedent(
    """
    mutation CreateSession($site_uuid: String!, $token: String!) {
      createAssistantSession(siteUuid: $site_uuid, token: $token) {
        assistantSession { sessionUuid status ownerPrincipal }
        replayed
        error { code message }
      }
    }
    """
)
PREPARE_MUT = textwrap.dedent(
    """
    mutation Prepare($token: String!, $consent: String!) {
      prepareLeadHandoff(
        token: $token
        consentPolicyVersion: $consent
        confirmedPayload: {name: "Jane Doe", email: "jane@example.com"}
      ) {
        leadHandoff { handoffUuid recoveryState }
        replayed
        error { code message }
      }
    }
    """
)
RECORD_OUTCOME_MUT = textwrap.dedent(
    """
    mutation Record($handoff_uuid: String!) {
      recordLeadHandoffOutcome(handoffUuid: $handoff_uuid, outcome: "submitting") {
        leadHandoff { handoffUuid recoveryState }
        error { code message }
      }
    }
    """
)
LEAD_HANDOFF_QUERY = textwrap.dedent(
    """
    query LeadHandoff($handoff_uuid: String!) {
      leadHandoff(handoffUuid: $handoff_uuid) {
        handoffUuid recoveryState revision remoteReceiptReference
      }
    }
    """
)


def principal(endpoint_id: str, part_id: str, user_id: str, *roles: str):
    return {
        "endpoint_id": endpoint_id,
        "part_id": part_id,
        "user_id": user_id,
        "roles": list(roles),
    }


def post(pool, query, variables=None, principal_json=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{pool.port}/graphql",
        data=json.dumps({"query": query, "variables": variables or {}}).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            **(
                {"X-Test-Principal": json.dumps(principal_json)}
                if principal_json
                else {}
            ),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def error_code(result, mutation):
    return result["data"][mutation]["error"] and result["data"][mutation]["error"]["code"]


def seed_marketing_connection(engine, partition_key, site_uuid, who):
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL app.tenant_id = :p"), {"p": partition_key})
        conn.execute(
            text(
                "INSERT INTO wme_marketing_connections "
                "(partition_key, connection_uuid, site_uuid, mapped_endpoint, "
                "mapped_partition, contract_version, allowed_operations, "
                "readiness_evidence, status, revision, created_by, updated_by) "
                "VALUES (:p, :c, :s, :e, :p, 'v1', '[\"prepareLeadHandoff\"]', "
                "'{}', 'active', 0, :who, :who)"
            ),
            {
                "p": partition_key,
                "c": uuid4().hex,
                "s": site_uuid,
                "e": "https://marketing-harness.local",
                "who": who,
            },
        )


@pytest.fixture(scope="module")
def pool():
    """One harness server for the module, backed by the container DB
    through the NON-superuser runtime role (RLS in force)."""
    url = os.environ["TEST_DATABASE_URL"]
    owner_engine = create_engine(url, pool_pre_ping=True)
    Base.table_prefix = "wme_"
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
    runtime_engine = create_engine(
        make_url(url).set(username=RUNTIME_ROLE, password=RUNTIME_PASSWORD),
        pool_pre_ping=True,
    )
    assert runtime_engine.dialect.name == "postgresql"

    os.environ[HMAC_REF] = "local-dev-hmac-key"  # throwaway local fixture value
    Config.SECRET_RESOLVER = None  # force the env-var fallback the engine owns
    Config.reset()
    dev_server.configure(
        make_url(url)
        .set(username=RUNTIME_ROLE, password=RUNTIME_PASSWORD)
        .render_as_string(hide_password=False)
    )

    server = dev_server.make_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield SimpleNamespace(
        port=server.server_address[1],
        runtime_engine=runtime_engine,
    )
    server.shutdown()
    server.server_close()
    thread.join(timeout=10)
    Config.reset()
    runtime_engine.dispose()
    owner_engine.dispose()


@pytest.fixture()
def partition():
    endpoint_id = f"harness-ep-{uuid4().hex[:8]}"
    return endpoint_id, f"harness-part-{uuid4().hex[:8]}"

def test_no_principal_is_denied_by_the_engine_guard(pool, partition):
    endpoint_id, part_id = partition
    # Only the part identity rides the header; user_id is absent. The
    # request still reaches the real dispatch, so the engine's own
    # actor guard denies it.
    _, body = post(
        pool,
        CREATE_TENANT_MUT,
        {"tenant_name": "Anon Tenant", "hmac_secret_ref": HMAC_REF},
        {"endpoint_id": endpoint_id, "part_id": part_id},
    )
    assert error_code(body, "createTenant") == "FORBIDDEN"

    # No header at all is transport-malformed per the wire contract.
    status, body = post(
        pool,
        CREATE_TENANT_MUT,
        {"tenant_name": "Anon Tenant", "hmac_secret_ref": HMAC_REF},
    )
    assert status == 400
    assert "errors" in body


def test_happy_path_over_http(pool, partition):
    endpoint_id, part_id = partition
    operator = principal(endpoint_id, part_id, "op#harness", "operator")

    _, tenant_body = post(
        pool,
        CREATE_TENANT_MUT,
        {"tenant_name": "Harness Tenant", "hmac_secret_ref": HMAC_REF},
        operator,
    )
    tenant = tenant_body["data"]["createTenant"]
    assert error_code(tenant_body, "createTenant") is None
    assert tenant["tenant"]["tenantUuid"] and tenant["replayed"] is False

    _, site_body = post(
        pool, CREATE_SITE_MUT, {"origin": "https://harness.example"}, operator
    )
    site = site_body["data"]["createSite"]
    assert error_code(site_body, "createSite") is None
    site_uuid = site["site"]["siteUuid"]

    _, put_body = post(
        pool, PUT_VERSION_MUT, {"site_uuid": site_uuid, "consent": "consent-v1"}, operator
    )
    version = put_body["data"]["putAssistantConfigVersion"]
    assert error_code(put_body, "putAssistantConfigVersion") is None
    config_version_uuid = version["assistantConfigVersion"]["configVersionUuid"]

    seed_marketing_connection(
        pool.runtime_engine, f"{endpoint_id}#{part_id}", site_uuid, "op#harness"
    )

    _, activate_body = post(
        pool,
        ACTIVATE_MUT,
        {"site_uuid": site_uuid, "config_version_uuid": config_version_uuid},
        operator,
    )
    activation = activate_body["data"]["activateAssistantConfig"]
    assert error_code(activate_body, "activateAssistantConfig") is None
    assert activation["site"]["activeConfigVersionUuid"] == config_version_uuid
    assert activation["assistantConfigVersion"]["status"] == "active"

    _, session_body = post(
        pool, CREATE_SESSION_MUT, {"site_uuid": site_uuid, "token": "harness-visitor-token"}, operator
    )
    session = session_body["data"]["createAssistantSession"]
    assert error_code(session_body, "createAssistantSession") is None
    assert session["assistantSession"]["status"] == "active"
    assert session["assistantSession"]["ownerPrincipal"] == "op#harness"

    _, prepare_body = post(
        pool, PREPARE_MUT, {"token": "harness-visitor-token", "consent": "consent-v1"}, operator
    )
    prepare = prepare_body["data"]["prepareLeadHandoff"]
    assert error_code(prepare_body, "prepareLeadHandoff") is None
    assert prepare["replayed"] is False
    assert prepare["leadHandoff"]["recoveryState"] == "Prepared"
    handoff_uuid = prepare["leadHandoff"]["handoffUuid"]

    _, read_body = post(pool, LEAD_HANDOFF_QUERY, {"handoff_uuid": handoff_uuid}, operator)
    owner_view = read_body["data"]["leadHandoff"]
    assert owner_view["recoveryState"] == "Prepared"
    assert owner_view["remoteReceiptReference"] is None

    other = principal(endpoint_id, f"{part_id}-other", "op#harness", "operator")
    _, cross_body = post(
        pool, RECORD_OUTCOME_MUT, {"handoff_uuid": handoff_uuid}, other
    )
    assert cross_body["data"]["recordLeadHandoffOutcome"]["leadHandoff"] is None
    assert error_code(cross_body, "recordLeadHandoffOutcome") == "TENANT_SCOPE_INVALID"

    _, owner_body = post(pool, LEAD_HANDOFF_QUERY, {"handoff_uuid": handoff_uuid}, operator)
    untouched = owner_body["data"]["leadHandoff"]
    assert untouched["recoveryState"] == "Prepared"
    assert untouched["remoteReceiptReference"] is None



def test_agent_principal_denied_at_human_decision(pool, partition):
    endpoint_id, part_id = partition
    agent = principal(endpoint_id, part_id, "agent:runtime-1", "agent")
    _, body = post(
        pool,
        PUT_VERSION_MUT,
        {"site_uuid": uuid4().hex, "consent": "consent-v1"},
        agent,
    )
    assert error_code(body, "putAssistantConfigVersion") == "FORBIDDEN"


def test_wrong_expected_revision_is_stale_subject(pool, partition):
    endpoint_id, part_id = partition
    operator = principal(endpoint_id, part_id, "op#harness", "operator")

    _, tenant_body = post(
        pool,
        CREATE_TENANT_MUT,
        {"tenant_name": "Stale Tenant", "hmac_secret_ref": HMAC_REF},
        operator,
    )
    assert error_code(tenant_body, "createTenant") is None
    _, site_body = post(
        pool, CREATE_SITE_MUT, {"origin": "https://stale.example"}, operator
    )
    site_uuid = site_body["data"]["createSite"]["site"]["siteUuid"]
    _, put_body = post(
        pool, PUT_VERSION_MUT, {"site_uuid": site_uuid, "consent": "consent-v1"}, operator
    )
    config_version_uuid = put_body["data"]["putAssistantConfigVersion"][
        "assistantConfigVersion"
    ]["configVersionUuid"]

    _, body = post(
        pool,
        ACTIVATE_MUT,
        {
            "site_uuid": site_uuid,
            "config_version_uuid": config_version_uuid,
            "expected_revision": 999,
        },
        operator,
    )
    assert error_code(body, "activateAssistantConfig") == "STALE_SUBJECT"


def test_malformed_request_returns_errors_payload(pool):
    req = urllib.request.Request(
        f"http://127.0.0.1:{pool.port}/graphql",
        data=b"not-json",
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status, body = resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        status, body = err.code, json.loads(err.read())
    assert status == 400
    assert "errors" in body
