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
  (TENANT_SCOPE_INVALID), and the original partition sees no change;
- behind the identity module (WMS_IDENTITY_URL set): a real token from the
  identity project's harness runs ping, the same token after logoutAll
  gets 401, and X-Test-Principal alone is refused.

Runs only when TEST_DATABASE_URL names a real PostgreSQL instance with
the alembic chain applied. The harness connects through the dedicated
non-superuser runtime role, so RLS is in force for every request. The
identity-backed tests also need WMI_DATABASE_URL (a ``postgresql://``
URL, the form the identity module accepts) and WMI_REDIS_URL for the
identity module's own database and Redis.
"""
from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
import textwrap
import threading
import time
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
PING_QUERY = "query P { ping }"

IDENTITY_PROJECT = pathlib.Path(__file__).resolve().parents[2].parent / "website_management_identity_engine"
IDENTITY_LOGIN_MUT = (
    "mutation Login($input: AuthLoginInput!) "
    "{ login(input: $input) { authToken requiresMfa } }"
)
IDENTITY_LOGOUT_ALL_MUT = "mutation LogoutAll($key: ID!) { logoutAll(idempotencyKey: $key) }"
IDENTITY_JWT_SECRET = "wme-identity-harness-test-secret"
IDENTITY_ADMIN_PASSWORD = "Wme-Harness-Test-Pass-2026!"  # throwaway local fixture value
IDENTITY_INSERT_ADMIN = textwrap.dedent(
    """
    INSERT INTO tenant_user (
        id, username, display_name, password_hash, password_changed_at, email,
        status, email_verified, created_by
    ) VALUES (
        CAST(:id AS UUID), :username, 'Engine harness admin', :password_hash,
        now(), :email, 'ACTIVE', TRUE, CAST(:id AS UUID)
    )
    """
)
IDENTITY_ASSIGN_PLATFORM_ROLE = (
    "INSERT INTO tenant_perm_user_role (user_id, role_id) "
    "SELECT CAST(:user_id AS UUID), r.id FROM tenant_perm_role r "
    "WHERE r.code = 'platform:super_admin' AND r.tenant_id IS NULL AND r.deleted_at IS NULL"
)
IDENTITY_DELETE_ADMIN = (
    "DELETE FROM tenant_user_session WHERE user_id = CAST(:user_id AS UUID)",
    "DELETE FROM tenant_user_login_attempt WHERE user_id = CAST(:user_id AS UUID) OR account = :email",
    "DELETE FROM tenant_perm_user_role WHERE user_id = CAST(:user_id AS UUID)",
    "DELETE FROM tenant_user WHERE id = CAST(:user_id AS UUID)",
)


def principal(endpoint_id: str, part_id: str, user_id: str, *roles: str):
    return {
        "endpoint_id": endpoint_id,
        "part_id": part_id,
        "user_id": user_id,
        "roles": list(roles),
    }


def post(pool, query, variables=None, principal_json=None, headers=None):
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
            **(headers or {}),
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
        {**operator, "is_admin": True},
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
        {**operator, "is_admin": True},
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


def identity_post(url, query, variables=None, headers=None):
    """One request to the identity harness; returns (status, json)."""
    req = urllib.request.Request(
        url,
        data=json.dumps({"query": query, "variables": variables or {}}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


def identity_login(harness):
    """A real access token for the harness's platform admin."""
    status, body = identity_post(
        f"{harness.url}/graphql",
        IDENTITY_LOGIN_MUT,
        {"input": {"email": harness.email, "password": IDENTITY_ADMIN_PASSWORD}},
    )
    assert status == 200 and "errors" not in body, body
    return body["data"]["login"]["authToken"]


def identity_headers(token, part_id):
    return {"Authorization": f"Bearer {token}", "Part-Id": part_id}


@pytest.fixture(scope="module")
def identity_harness(tmp_path_factory):
    """The identity project's dev harness as its own process on a free
    loopback port, with a platform admin to sign in as (the rows the
    bootstrap script writes for a fresh database)."""
    missing = [
        name for name in ("WMI_DATABASE_URL", "WMI_REDIS_URL") if not os.environ.get(name)
    ]
    if missing:
        pytest.skip(
            "; ".join(missing) + " unset; the identity-backed harness tests "
            "need the identity module's database and Redis, so they skip"
        )
    if not IDENTITY_PROJECT.is_dir():
        pytest.fail(f"the identity project is not next to the engine: {IDENTITY_PROJECT}")

    email = f"wme-harness-{uuid4().hex[:8]}@example.test"
    admin_id = uuid4()
    sys.path.insert(0, str(IDENTITY_PROJECT))
    try:
        from website_management_identity_engine.utils.security import hash_password

        password_hash = hash_password(IDENTITY_ADMIN_PASSWORD)
    finally:
        sys.path.remove(str(IDENTITY_PROJECT))
    admin_engine = create_engine(os.environ["WMI_DATABASE_URL"], pool_pre_ping=True)
    with admin_engine.begin() as conn:
        conn.execute(
            text(IDENTITY_INSERT_ADMIN),
            {
                "id": str(admin_id),
                "username": email.partition("@")[0],
                "password_hash": password_hash,
                "email": email,
            },
        )
        conn.execute(text(IDENTITY_ASSIGN_PLATFORM_ROLE), {"user_id": str(admin_id)})

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    log_path = tmp_path_factory.mktemp("identity") / "dev_server.log"
    log = open(log_path, "wb")
    process = subprocess.Popen(
        [sys.executable, "-m", "website_management_identity_engine.dev_server", "--port", str(port)],
        cwd=IDENTITY_PROJECT,
        env={
            **os.environ,
            "WMI_JWT_SECRET": IDENTITY_JWT_SECRET,
            "WMI_INITIALIZE_TABLES": "1",
        },
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            if process.poll() is not None:
                pytest.fail(f"the identity harness exited at start:\n{log_path.read_text(errors='replace')}")
            try:
                with urllib.request.urlopen(f"{url}/health", timeout=2) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() > deadline:
                pytest.fail(f"the identity harness did not answer /health:\n{log_path.read_text(errors='replace')}")
            time.sleep(0.2)
        yield SimpleNamespace(
            url=url,
            email=email,
            part_id=str(uuid4()),
            admin_id=admin_id,
            admin_engine=admin_engine,
        )
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        log.close()
        with admin_engine.begin() as conn:
            for statement in IDENTITY_DELETE_ADMIN:
                conn.execute(text(statement), {"user_id": str(admin_id), "email": email})
        admin_engine.dispose()


@pytest.fixture()
def identity_engine(pool, identity_harness, monkeypatch):
    """The engine harness with its principals verified by the identity harness."""
    monkeypatch.setenv("WMS_IDENTITY_URL", identity_harness.url)
    return pool


def test_identity_token_runs_ping(identity_engine, identity_harness):
    token = identity_login(identity_harness)
    status, body = post(
        identity_engine,
        PING_QUERY,
        headers=identity_headers(token, identity_harness.part_id),
    )
    assert status == 200
    assert body == {"data": {"ping": "pong"}}


def test_revoked_identity_token_gets_401(identity_engine, identity_harness):
    token = identity_login(identity_harness)
    headers = identity_headers(token, identity_harness.part_id)
    status, body = identity_post(
        f"{identity_harness.url}/graphql",
        IDENTITY_LOGOUT_ALL_MUT,
        {"key": uuid4().hex},
        headers,
    )
    assert status == 200 and body["data"]["logoutAll"] is True
    status, body = post(identity_engine, PING_QUERY, headers=headers)
    assert status == 401
    assert "errors" in body


def test_test_principal_is_refused_behind_the_identity_module(
    identity_engine, identity_harness, partition
):
    endpoint_id, part_id = partition
    operator = principal(endpoint_id, part_id, "op#harness", "operator")
    status, body = post(identity_engine, PING_QUERY, principal_json=operator)
    assert status == 401
    assert "errors" in body
    status, _ = post(
        identity_engine,
        PING_QUERY,
        principal_json={**operator, "is_admin": True},
        headers={"Authorization": "Bearer not-a-token"},
    )
    assert status == 401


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
