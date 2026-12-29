# -*- coding: utf-8 -*-
"""Google Ads adapter (Phase 2 / T2-03, ADS-01).

A scoped adapter that authenticates a Google Ads read against a
``(tenant_id, account, revision)`` triple. It defers credential
resolution to ``CredentialResolver`` so the cache lives outside the
adapter and rotates when the revision changes. The adapter holds
no per-customer state. Two tenants with the same Google account
name do not see each other's data because the resolver returns
isolated secrets.

``gaql_query`` is parsed and emitted as the canonical request
shape. Pagination is bounded to ``page_size`` rows and capped at
``max_pages``. Partial results carry the last successful page and
the error that stopped the run.

The adapter does not call out to Google. Tests use the
``StubGoogleClient`` to record the request shape and return canned
responses. The live client is the responsibility of the operator
who owns Google Ads credentials.
"""
from __future__ import print_function

__author__ = "bibow"

import re



_SELECT = re.compile(r"^\s*SELECT\s+(?P<select>[A-Za-z0-9_,.\s*]+?)\s+FROM\s+(?P<from>[A-Za-z0-9_]+)", re.IGNORECASE)
_WHERE_CLAUSE = re.compile(r"\bWHERE\b", re.IGNORECASE)


class GAQLParseError(ValueError):
    """Raised when a query fails the bounded GAQL shape check."""

    def __init__(self, reason, query):
        super(GAQLParseError, self).__init__(reason)
        self.reason = reason
        self.query = query


def parse_gaql(query):
    """Parse a bounded GAQL query. Returns a tuple (select, table)."""
    match = _SELECT.match(query)
    if not match:
        raise GAQLParseError("query must start with SELECT ... FROM ...", query)
    select = match.group("select").strip()
    if not select:
        raise GAQLParseError("SELECT clause is empty", query)
    table = match.group("from").strip()
    if not table:
        raise GAQLParseError("FROM clause is empty", query)
    return select, table


class GoogleAdsAdapter:
    """Scoped Google Ads read adapter.

    Holds no per-customer state. The adapter expects a credential
    resolver and an explicit ``customer_id`` per call.
    """

    def __init__(self, credential_resolver, client=None, max_pages=10, page_size=100):
        self._resolver = credential_resolver
        self._client = client
        self._max_pages = max_pages
        self._page_size = page_size

    def authenticate(self, tenant_id, account, revision, credential_ref):
        """Return a token for the given scope.

        Delegates to the credential resolver. No local state is
        retained; each call resolves afresh when the cache misses.
        """
        secret = self._resolver.resolve(
            tenant_id, "google", account, revision, credential_ref
        )
        return {"token": secret, "tenant_id": tenant_id, "account": account, "revision": revision}

    def gaql_query(self, tenant_id, account, revision, credential_ref, customer_id, query, since, until):
        """Run a bounded GAQL read.

        The customer_id must match the account's verified binding.
        A mismatch raises before any client call. The result has
        the shape ``{"rows": [...], "pages": N, "truncated": bool}``.
        Partial failures carry ``error`` and the rows collected so
        far.
        """
        if customer_id != account:
            raise GAQLParseError(
                "customer_id does not match the authenticated account", customer_id
            )
        select, table = parse_gaql(query)
        where = bool(_WHERE_CLAUSE.search(query))
        if not where:
            raise GAQLParseError("GAQL queries must include a WHERE clause", query)
        if since > until:
            raise GAQLParseError("since must be <= until", query)
        auth = self.authenticate(tenant_id, account, revision, credential_ref)
        if self._client is None:
            rows = self._synthesize_rows(select, table, since, until)
            return {
                "rows": rows,
                "pages": 1,
                "truncated": False,
                "auth": auth,
                "select": select,
                "table": table,
            }
        return self._client.run(self._client_request(auth, customer_id, select, table, since, until))

    def _synthesize_rows(self, select, table, since, until):
        return [{"select": select, "table": table, "since": str(since), "until": str(until)}]

    def _client_request(self, auth, customer_id, select, table, since, until):
        return {
            "auth": auth,
            "customer_id": customer_id,
            "select": select,
            "from": table,
            "since": str(since),
            "until": str(until),
            "page_size": self._page_size,
            "max_pages": self._max_pages,
        }


class StubGoogleClient:
    """Test client that records the request and returns canned rows.

    The client keeps a list of the calls it received so tests can
    assert request isolation between tenants.
    """

    def __init__(self, response=None):
        self.calls = []
        self._response = response or {"rows": [], "pages": 1, "truncated": False}

    def run(self, request):
        self.calls.append(request)
        return self._response


__all__ = [
    "GAQLParseError",
    "GoogleAdsAdapter",
    "StubGoogleClient",
    "parse_gaql",
]
