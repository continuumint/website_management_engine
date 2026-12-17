# -*- coding: utf-8 -*-
"""The dev harness behind the identity module (WMS_IDENTITY_URL set):
the principal comes from the identity module's /verify answer alone,
X-Test-Principal is ignored, and every other outcome is a refusal.

A stub stands in for the identity module here; test_dev_server_http.py
runs the real one."""
from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from website_management_engine import dev_server

PING = {"query": "query P { ping }", "variables": {}}
CLAIMS = {
    "user_id": "u#1",
    "sub": "u#1",
    "is_admin": True,
    "tenant_id": "t#1",
    "roles": ["tenant_admin"],
    "session_id": "s#1",
    "username": "admin",
    "proof": "signed",
}
SIGNED_IN = {"Authorization": "Bearer real-token", "Part-Id": "t#1"}
FORGED_ADMIN = json.dumps(
    {"endpoint_id": "ep1", "part_id": "t#1", "user_id": "x", "is_admin": True}
)
REVOKED = {"errors": [{"message": "session revoked"}]}
NOT_A_MEMBER = {"errors": [{"message": "not a member of the tenant"}]}
NOT_CONFIRMED = {"errors": [{"message": "the identity module did not confirm the caller"}]}


@pytest.fixture
def identity_stub(monkeypatch):
    """A stub /verify answering with ``answer`` (status, body) and
    recording the request it had under ``seen``."""
    stub = {"answer": (200, CLAIMS), "seen": None}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            stub["seen"] = {
                "path": self.path,
                "body": json.loads(self.rfile.read(length)),
                "authorization": self.headers.get("Authorization"),
                "part_id": self.headers.get("Part-Id"),
            }
            status, payload = stub["answer"]
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("WMS_IDENTITY_URL", f"http://127.0.0.1:{server.server_address[1]}")
    try:
        yield stub
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_claims_become_the_engine_principal(identity_stub):
    principal, refusal = dev_server.resolve_principal(SIGNED_IN, PING)
    assert refusal is None
    assert principal == {
        "endpoint_id": "wme-local",
        "part_id": "t#1",
        "user_id": "u#1",
        "roles": ["tenant_admin"],
        "is_admin": True,
    }
    seen = identity_stub["seen"]
    assert seen["path"] == "/verify"
    assert seen["authorization"] == "Bearer real-token"
    assert seen["part_id"] == "t#1"
    assert seen["body"] == PING


def test_string_admin_flag_is_not_a_platform_admin(identity_stub):
    identity_stub["answer"] = (200, {**CLAIMS, "is_admin": "true"})
    principal, _ = dev_server.resolve_principal(SIGNED_IN, PING)
    assert principal["is_admin"] is False


@pytest.mark.parametrize("status, body", [(401, REVOKED), (403, NOT_A_MEMBER)])
def test_identity_refusal_is_answered_as_such(identity_stub, status, body):
    identity_stub["answer"] = (status, body)
    assert dev_server.resolve_principal(SIGNED_IN, PING) == (None, (status, body))


@pytest.mark.parametrize("answer", [(200, None), (500, REVOKED), (302, {})])
def test_any_other_identity_answer_refuses_the_caller(identity_stub, answer):
    identity_stub["answer"] = answer
    assert dev_server.resolve_principal(SIGNED_IN, PING) == (None, (401, NOT_CONFIRMED))


def test_unreachable_identity_module_refuses_the_caller(monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        monkeypatch.setenv("WMS_IDENTITY_URL", f"http://127.0.0.1:{probe.getsockname()[1]}")
    assert dev_server.resolve_principal(SIGNED_IN, PING) == (None, (401, NOT_CONFIRMED))


def test_missing_authorization_is_refused_without_asking_the_identity_module(identity_stub):
    headers = {"X-Test-Principal": FORGED_ADMIN, "Part-Id": "t#1"}
    assert dev_server.handle_graphql(PING, headers) == (
        401,
        {"errors": [{"message": "Authorization header is required"}]},
    )
    assert identity_stub["seen"] is None


def test_test_principal_is_ignored_behind_the_identity_module(identity_stub):
    identity_stub["answer"] = (401, REVOKED)
    headers = {**SIGNED_IN, "X-Test-Principal": FORGED_ADMIN}
    assert dev_server.handle_graphql(PING, headers) == (401, REVOKED)
    assert identity_stub["seen"]["authorization"] == "Bearer real-token"


def test_claims_without_a_tenant_never_reach_the_engine(identity_stub):
    identity_stub["answer"] = (200, {k: v for k, v in CLAIMS.items() if k != "tenant_id"})
    status, body = dev_server.handle_graphql(PING, SIGNED_IN)
    assert status == 400
    assert body["errors"][0]["message"].startswith("the identity claims name no tenant")
