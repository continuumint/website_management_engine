# -*- coding: utf-8 -*-
"""Local dev/test HTTP harness for the engine's real GraphQL dispatch.

Serves ``POST /graphql`` with ``{"query": ..., "variables": ...}`` and
answers exactly what production :func:`main.dispatch_graphql` answers:
the same dispatch, guard path and RLS scope, mapped onto the
``{"data": ...} / {"errors": [...]}`` wire shape. Nothing here bypasses
``utils.actors`` / ``utils.rls``.

The gateway principal arrives on the ``X-Test-Principal`` header as a
JSON object with the gateway identity fields the engine already reads
(``endpoint_id``, ``part_id``, ``user_id``, ``roles``, ``on_behalf_of``).
A request without that header is dispatched with part identity only, so
the engine's own guards fail closed (FORBIDDEN) instead of the harness
short-circuiting.

Tenant secret references resolve through the environment variable named
by the reference (the crypto fallback) or an injected
``Config.SECRET_RESOLVER`` before ``serve`` starts.

Startup::

    TEST_DATABASE_URL=postgresql+psycopg2://<user>:<pw>@127.0.0.1:5432/wme \
        python -m website_management_engine.dev_server --port 5599
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple

from .handlers.config import Config
from .main import dispatch_graphql

logger = logging.getLogger("wme.dev_server")

PRINCIPAL_HEADER = "X-Test-Principal"


def configure(database_url: str) -> None:
    """Initialize the engine's Config singleton for this process."""
    Config.initialize(
        logger.getChild("config"),
        {
            "db_backend": "postgresql",
            "database_url": database_url,
        },
    )


def _dispatch_params(request_body: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """Build the dispatch params a gateway route handler would build.

    Auth-injected identity (the harness header) wins over anything the
    request body carries, mirroring ``router_builder``'s anti-spoofing
    order. Returns (params, error).
    """
    principal: Dict[str, Any] = {}
    raw = request_body.pop(PRINCIPAL_HEADER, None)

    if not raw:
        return {}, "missing X-Test-Principal header"
    try:
        principal = json.loads(raw)
    except ValueError:
        return {}, "X-Test-Principal is not valid JSON"
    if not isinstance(principal, dict):
        return {}, "X-Test-Principal must be a JSON object"

    endpoint_id = str(principal.pop("endpoint_id", "") or "")
    part_id = str(principal.pop("part_id", "") or "")
    partition_key = str(principal.pop("partition_key", "") or "")
    if not endpoint_id or not part_id or (
        partition_key and partition_key != f"{endpoint_id}#{part_id}"
    ):
        return {}, "X-Test-Principal needs endpoint_id and part_id"

    context: Dict[str, Any] = {
        "partition_key": partition_key or f"{endpoint_id}#{part_id}",
        "endpoint_id": endpoint_id,
        "part_id": part_id,
        **principal,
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


def handle_graphql(request_body: Dict[str, Any], principal_json: str) -> Tuple[int, Any]:
    """One HTTP request through the real dispatch. Returns (status, json)."""
    request_body = dict(request_body or {})
    if principal_json:
        request_body[PRINCIPAL_HEADER] = principal_json
    params, error = _dispatch_params(request_body)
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
        principal_json = self.headers.get(PRINCIPAL_HEADER) or ""
        status, result = handle_graphql(request_body, principal_json)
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
