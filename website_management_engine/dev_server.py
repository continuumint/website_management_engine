# -*- coding: utf-8 -*-
"""Local dev/test HTTP harness for the engine's real GraphQL dispatch.

Serves ``POST /graphql`` with ``{"query": ..., "variables": ...}`` and
answers exactly what production :func:`main.dispatch_graphql` answers:
the same dispatch, guard path and RLS scope, mapped onto the
``{"data": ...} / {"errors": [...]}`` wire shape. Nothing here bypasses
``utils.actors`` / ``utils.rls``.

The principal reaches the harness one of two ways:

- Without ``WMS_IDENTITY_URL``, the ``X-Test-Principal`` header carries a
  JSON object with the gateway identity fields the engine already reads
  (``endpoint_id``, ``part_id``, ``user_id``, ``roles``, ``on_behalf_of``,
  ``is_admin``). A request without that header is answered 400.
- With ``WMS_IDENTITY_URL`` set, every request must carry an
  ``Authorization`` header: the harness posts it with the ``Part-Id``
  header and the GraphQL query to ``<WMS_IDENTITY_URL>/verify``, the
  identity module's token checker. A 200 builds the principal from the
  claims it returns (``tenant_id`` becomes ``part_id``); its 401 or 403
  is answered as such, and any other outcome is a refusal. The
  ``X-Test-Principal`` header is ignored.

The engine's own guards still run on every dispatched request.

Tenant secret references resolve through the environment variable named
by the reference (the crypto fallback) or an injected
``Config.SECRET_RESOLVER`` before ``serve`` starts.

Startup::

    TEST_DATABASE_URL=postgresql+psycopg2://<user>:<pw>@127.0.0.1:5432/wme \
        python -m website_management_engine.dev_server --port 5599

With the identity harness listening on port 3199, add
``WMS_IDENTITY_URL=http://127.0.0.1:3199`` to that command.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple

from .handlers.config import Config
from .main import dispatch_graphql

logger = logging.getLogger("wme.dev_server")

PRINCIPAL_HEADER = "X-Test-Principal"
IDENTITY_URL_ENV = "WMS_IDENTITY_URL"
AUTHORIZATION_HEADER = "Authorization"
PART_ID_HEADER = "Part-Id"
DEFAULT_ENDPOINT_ID = "wme-local"
IDENTITY_TIMEOUT_SECONDS = 10

Refusal = Tuple[int, Dict[str, Any]]  # the HTTP status and JSON body


def identity_url() -> Optional[str]:
    """The identity module's base URL; set only where sign-in runs through it."""
    return (os.environ.get(IDENTITY_URL_ENV) or "").strip() or None


def principal_from_claims(claims: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[Refusal]]:
    """The engine principal for the identity module's claims (identity plan
    §7): ``tenant_id`` is the partition's ``part_id``; the claims name no
    endpoint, so the harness uses its own."""
    part_id = str(claims.get("tenant_id") or "")
    if not part_id:
        return None, (
            400,
            {"errors": [{"message": "the identity claims name no tenant; send a Part-Id header"}]},
        )
    return {
        "endpoint_id": DEFAULT_ENDPOINT_ID,
        "part_id": part_id,
        "user_id": str(claims.get("user_id") or ""),
        "roles": [str(role) for role in claims.get("roles") or []],
        "is_admin": claims.get("is_admin") is True,
    }, None


def verified_principal(
    url: str, headers: Any, request_body: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[Refusal]]:
    """The principal the identity module confirms for one request.

    The identity module's 401 or 403 is answered as it came; any other
    outcome, including an unreachable module, is a refusal.
    """
    forwarded = {
        "Content-Type": "application/json",
        AUTHORIZATION_HEADER: headers.get(AUTHORIZATION_HEADER) or "",
    }
    if headers.get(PART_ID_HEADER):
        forwarded[PART_ID_HEADER] = headers.get(PART_ID_HEADER)
    request = urllib.request.Request(
        f"{url.rstrip('/')}/verify",
        data=json.dumps(request_body).encode("utf-8"),
        headers=forwarded,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=IDENTITY_TIMEOUT_SECONDS) as response:
            status, body = response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        status = error.code
        try:
            body = json.loads(error.read() or b"null")
        except ValueError:
            body = None
    except (OSError, ValueError):
        status, body = None, None
    if status == 200 and isinstance(body, dict):
        return principal_from_claims(body)
    if status in (401, 403):
        return None, (
            status,
            body
            if isinstance(body, dict)
            else {"errors": [{"message": "the identity module refused the request"}]},
        )
    return None, (
        401,
        {"errors": [{"message": "the identity module did not confirm the caller"}]},
    )


def resolve_principal(
    headers: Any, request_body: Dict[str, Any]
) -> Tuple[Optional[Dict[str, Any]], Optional[Refusal]]:
    """The principal for one request and, when it is refused, the refusal.

    Identity mode (``WMS_IDENTITY_URL`` set) never reads the
    ``X-Test-Principal`` header; header mode is the local default.
    """
    url = identity_url()
    if url:
        if not headers.get(AUTHORIZATION_HEADER):
            return None, (401, {"errors": [{"message": "Authorization header is required"}]})
        return verified_principal(url, headers, request_body)

    raw = headers.get(PRINCIPAL_HEADER) or ""
    if not raw:
        return None, (400, {"errors": [{"message": "missing X-Test-Principal header"}]})
    try:
        principal = json.loads(raw)
    except ValueError:
        return None, (400, {"errors": [{"message": "X-Test-Principal is not valid JSON"}]})
    if not isinstance(principal, dict):
        return None, (400, {"errors": [{"message": "X-Test-Principal must be a JSON object"}]})
    return principal, None


def configure(database_url: str) -> None:
    """Initialize the engine's Config singleton for this process."""
    Config.initialize(
        logger.getChild("config"),
        {
            "db_backend": "postgresql",
            "database_url": database_url,
        },
    )


def _dispatch_params(principal: Dict[str, Any], request_body: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """Build the dispatch params a gateway route handler would build.

    The verified principal wins over anything the request body carries,
    mirroring ``router_builder``'s anti-spoofing order. Returns
    (params, error).
    """
    endpoint_id = str(principal.get("endpoint_id") or "")
    part_id = str(principal.get("part_id") or "")
    partition_key = str(principal.get("partition_key") or "")
    if not endpoint_id or not part_id or (
        partition_key and partition_key != f"{endpoint_id}#{part_id}"
    ):
        return {}, "the principal needs endpoint_id and part_id"

    context: Dict[str, Any] = {
        **principal,
        "partition_key": partition_key or f"{endpoint_id}#{part_id}",
        "endpoint_id": endpoint_id,
        "part_id": part_id,
    }
    return (
        {
            "endpoint_id": endpoint_id,
            "part_id": part_id,
            "partition_key": context["partition_key"],
            "context": context,
            "query": request_body.get("query"),
            "variables": request_body.get("variables") or {},
            "operation_name": request_body.get("operation_name"),
        },
        "",
    )


def handle_graphql(request_body: Dict[str, Any], headers: Any) -> Tuple[int, Any]:
    """One HTTP request through the real dispatch. Returns (status, json)."""
    principal, refusal = resolve_principal(headers, dict(request_body or {}))
    if refusal:
        return refusal
    params, error = _dispatch_params(principal, request_body)
    if error:
        return 400, {"errors": [{"message": error}]}
    try:
        response = dispatch_graphql(**params)
    except Exception as exc:  # transport-level failure: never a guard result
        logger.exception("dispatch_graphql failed")
        return 500, {"errors": [{"message": str(exc)}]}

    status = response.get("statusCode") if isinstance(response, dict) else None
    body = response.get("body") if isinstance(response, dict) else response
    try:
        result = json.loads(body) if isinstance(body, str) else body
    except (TypeError, ValueError):
        result = {"errors": [{"message": "unparseable dispatch response"}]}
    return (int(status) if isinstance(status, int) else 200), result


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/graphql":
            self._send(404, {"errors": [{"message": "unknown path"}]})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            request_body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, {"errors": [{"message": "malformed JSON body"}]})
            return
        if not isinstance(request_body, dict) or not request_body.get("query"):
            self._send(
                400,
                {"errors": [{"message": 'expected {"query": ..., "variables": ...}'}]},
            )
            return
        status, result = handle_graphql(request_body, self.headers)
        self._send(status or 200, result)

    def _send(self, status: int, payload: Any) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        logger.info("POST %s -> %s", self.path, format % args)


def make_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """Bind the harness; port 0 picks a free port (for in-process tests)."""
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def serve(host: str, port: int, database_url: Optional[str]) -> None:
    if not database_url:
        sys.exit("TEST_DATABASE_URL is required: point it at a PostgreSQL URL")
    configure(database_url)
    server = make_server(host, port)
    bound = f"http://{host}:{server.server_address[1]}/graphql"
    logger.info("wme dev harness listening on %s", bound)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(
        description="Local HTTP harness for wme's real GraphQL dispatch",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5599)
    args = parser.parse_args()
    serve(args.host, args.port, os.environ.get("TEST_DATABASE_URL"))


if __name__ == "__main__":
    main()
