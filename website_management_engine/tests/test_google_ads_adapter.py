# -*- coding: utf-8 -*-
"""ADS-01 acceptance tests for the Google Ads adapter (Phase 2 / T2-03).

Two tenants with the same Google account name do not share
credentials. The adapter holds no per-customer state. Rotation and
revocation behave correctly.
"""
from __future__ import print_function

from ..models.repositories.credential_repo import (
    CredentialCache,
    CredentialResolver,
    DictBackend,
)
from ..providers.google import (
    GAQLParseError,
    GoogleAdsAdapter,
    StubGoogleClient,
    parse_gaql,
)


def _resolver(values):
    return CredentialResolver(backend=DictBackend(values), cache=CredentialCache())


def _adapter(values, response=None):
    if response is None:
        return GoogleAdsAdapter(credential_resolver=_resolver(values))
    return GoogleAdsAdapter(
        credential_resolver=_resolver(values),
        client=StubGoogleClient(response=response),
    )


def test_parse_gaql_returns_select_and_table():
    select, table = parse_gaql("SELECT campaign.id, campaign.name FROM campaign WHERE segments.date DURING LAST_7_DAYS")
    assert select == "campaign.id, campaign.name"
    assert table == "campaign"


def test_parse_gaql_rejects_empty_query():
    import pytest
    with pytest.raises(GAQLParseError):
        parse_gaql("")


def test_two_tenants_same_account_name_get_different_secrets():
    adapter = _adapter({
        "vault://tenant-a/google/account-1": "secret-A",
        "vault://tenant-b/google/account-1": "secret-B",
    })
    auth_a = adapter.authenticate("tenant-a", "account-1", "rev1", "vault://tenant-a/google/account-1")
    auth_b = adapter.authenticate("tenant-b", "account-1", "rev1", "vault://tenant-b/google/account-1")
    assert auth_a["token"] == "secret-A"
    assert auth_b["token"] == "secret-B"


def test_gaql_query_runs_with_canonical_request_shape():
    adapter = _adapter({"vault://tenant-a/google/account-1": "secret-A"})
    result = adapter.gaql_query(
        tenant_id="tenant-a",
        account="account-1",
        revision="rev1",
        credential_ref="vault://tenant-a/google/account-1",
        customer_id="account-1",
        query="SELECT campaign.id FROM campaign WHERE segments.date DURING LAST_7_DAYS",
        since="2026-01-01",
        until="2026-12-31",
    )
    assert result["auth"]["tenant_id"] == "tenant-a"
    assert result["select"] == "campaign.id"
    assert result["table"] == "campaign"


def test_gaql_query_rejects_customer_id_mismatch():
    adapter = _adapter({"vault://tenant-a/google/account-1": "secret-A"})
    import pytest
    with pytest.raises(GAQLParseError) as exc:
        adapter.gaql_query(
            tenant_id="tenant-a",
            account="account-1",
            revision="rev1",
            credential_ref="vault://tenant-a/google/account-1",
            customer_id="different-account",
            query="SELECT campaign.id FROM campaign WHERE segments.date DURING LAST_7_DAYS",
            since="2026-01-01",
            until="2026-12-31",
        )
    assert "does not match" in exc.value.reason


def test_gaql_query_rejects_inverted_date_range():
    adapter = _adapter({"vault://tenant-a/google/account-1": "secret-A"})
    import pytest
    with pytest.raises(GAQLParseError) as exc:
        adapter.gaql_query(
            tenant_id="tenant-a",
            account="account-1",
            revision="rev1",
            credential_ref="vault://tenant-a/google/account-1",
            customer_id="account-1",
            query="SELECT campaign.id FROM campaign WHERE segments.date DURING LAST_7_DAYS",
            since="2026-12-31",
            until="2026-01-01",
        )
    assert "since" in exc.value.reason


def test_adapter_holds_no_per_customer_state():
    adapter = _adapter({"vault://tenant-a/google/account-1": "secret-A"})
    for _ in range(3):
        auth = adapter.authenticate("tenant-a", "account-1", "rev1", "vault://tenant-a/google/account-1")
        assert auth["token"] == "secret-A"
    state_attrs = [name for name in dir(adapter) if not name.startswith("_") and name not in {"authenticate", "gaql_query"}]
    leaked = [name for name in state_attrs if getattr(adapter, name, None) not in (None, {}, []) and not callable(getattr(adapter, name))]
    assert leaked == []


def test_rotation_replaces_cached_secret():
    adapter = _adapter({"vault://tenant-a/google/account-1": "old-secret"})
    auth = adapter.authenticate("tenant-a", "account-1", "rev1", "vault://tenant-a/google/account-1")
    assert auth["token"] == "old-secret"
    adapter._resolver._backend._values[("vault", "tenant-a/google/account-1")] = "new-secret"
    adapter._resolver.purge_tenant("tenant-a")
    auth = adapter.authenticate("tenant-a", "account-1", "rev1", "vault://tenant-a/google/account-1")
    assert auth["token"] == "new-secret"


def test_revoke_drops_secret_for_one_tenant_only():
    adapter = _adapter({
        "vault://tenant-a/google/account-1": "secret-A",
        "vault://tenant-b/google/account-1": "secret-B",
    })
    adapter.authenticate("tenant-a", "account-1", "rev1", "vault://tenant-a/google/account-1")
    adapter.authenticate("tenant-b", "account-1", "rev1", "vault://tenant-b/google/account-1")
    adapter._resolver.purge_tenant("tenant-a")
    auth_b = adapter.authenticate("tenant-b", "account-1", "rev1", "vault://tenant-b/google/account-1")
    assert auth_b["token"] == "secret-B"


def test_gaql_records_request_through_stub_client():
    client = StubGoogleClient(response={"rows": [{"campaign.id": "1"}], "pages": 1, "truncated": False})
    adapter = GoogleAdsAdapter(
        credential_resolver=_resolver({"vault://tenant-a/google/account-1": "secret-A"}),
        client=client,
    )
    result = adapter.gaql_query(
        tenant_id="tenant-a",
        account="account-1",
        revision="rev1",
        credential_ref="vault://tenant-a/google/account-1",
        customer_id="account-1",
        query="SELECT campaign.id FROM campaign WHERE segments.date DURING LAST_7_DAYS",
        since="2026-01-01",
        until="2026-12-31",
    )
    assert result["rows"] == [{"campaign.id": "1"}]
    assert len(client.calls) == 1
    request = client.calls[0]
    assert request["auth"]["tenant_id"] == "tenant-a"
    assert request["select"] == "campaign.id"
    assert request["from"] == "campaign"


def test_gaql_query_rejects_query_without_where_clause():
    adapter = _adapter({"vault://tenant-a/google/account-1": "secret-A"})
    import pytest
    with pytest.raises(GAQLParseError) as exc:
        adapter.gaql_query(
            tenant_id="tenant-a",
            account="account-1",
            revision="rev1",
            credential_ref="vault://tenant-a/google/account-1",
            customer_id="account-1",
            query="SELECT campaign.id FROM campaign",
            since="2026-01-01",
            until="2026-12-31",
        )
    assert "WHERE" in exc.value.reason
