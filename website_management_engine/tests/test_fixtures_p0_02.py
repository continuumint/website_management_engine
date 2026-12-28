# -*- coding: utf-8 -*-
"""P0-02 fixture set for the lead handoff state machine.

The Phase 0 gate P0-02 names five fixture cases with defined
results: valid, denied, duplicate, conflicting, and pending. Each
function below exercises one case end-to-end against the SQLite
fixture and asserts the recovery_state and any failure code the gate
names.

The test uses only the in-memory SQLite fixture, which the conftest
document explicitly labels as "pure-logic guard/state/persistence
tests only". Tenant isolation and RLS are out of scope for this
file and remain the responsibility of the
tests/test_postgres_certification.py suite under TEST_DATABASE_URL.
"""

from __future__ import annotations

import pytest

from website_management_engine.mutations.activate_assistant_config import (
    ActivateAssistantConfig,
)
from website_management_engine.mutations.assistant_session import (
    CreateAssistantSession,
)
from website_management_engine.mutations.create_site import CreateSite
from website_management_engine.mutations.create_tenant import CreateTenant
from website_management_engine.mutations.lead_handoff import (
    PrepareLeadHandoff,
    RecordLeadHandoffOutcome,
)
from website_management_engine.mutations.put_assistant_config_version import (
    PutAssistantConfigVersion,
)
from website_management_engine.tests.conftest import (
    fake_info,
    principal_context,
)
from website_management_engine.models.repositories import get_repo
from website_management_engine.utils.errors import EngineError, CONFLICT


pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Local harness. Mirrors the helpers in test_mutations_sqlite.py without
# importing them, so the file stands alone.


SITE_ORIGIN = "https://demo.example.test"
SITE_UUID = "site_001"
SESSION_TOKEN = "phase-zero-fixture-token"
SUBMISSION_KEY = "e03-submission-key"


def payload_error(result):
    err = getattr(result, "error", None)
    if err is None:
        return None
    return err.code.value if hasattr(err.code, "value") else err.code


def create_tenant():
    info = fake_info(principal_context())
    return CreateTenant.mutate(
        None,
        fake_info({**info.context, "is_admin": True}),
        tenant_name="Acme",
        hmac_secret_ref="WME_TEST_HMAC_KEY",
    )


def create_site(info):
    return CreateSite.mutate(None, info, origin=SITE_ORIGIN)


def put_config(info, site_uuid):
    return PutAssistantConfigVersion.mutate(
        None,
        info,
        site_uuid=site_uuid,
        consent_policy_version="consent-v1",
        model_provider="provider-x",
        model_name="model-x",
        model_terms_version="terms-v1",
        knowledge_scope={"topics": ["product"]},
        allowed_lead_fields=["email"],
        session_expiry_policy={"session_ttl_seconds": 3600},
    )


def seed_connection(site_uuid):
    repo = get_repo("marketing_connection")
    repo.insert_update(
        fake_info({**principal_context(), "is_admin": True}),
        partition_key="ep1#part1",
        connection_uuid="conn-1",
        site_uuid=site_uuid,
        mapped_endpoint="marketing.local",
        mapped_partition="mkt#part1",
        contract_version="1.0.0",
        allowed_operations=["local_only_intake"],
        readiness_evidence={"local_intake_certified": True},
        status="active",
        updated_by="op#1",
    )


def _setup_active_config():
    create_tenant()
    operator = fake_info({**principal_context(roles=["operator"])})
    site = create_site(operator)
    cfg = put_config(operator, site.site.site_uuid)
    seed_connection(site.site.site_uuid)
    approver = fake_info({**principal_context(roles=["approver"])})
    activated = ActivateAssistantConfig.mutate(
        None,
        approver,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
        expected_revision=None,
    )
    assert payload_error(activated) is None
    agent = fake_info({**principal_context(user_id="agent:r1", roles=["agent"])})
    session = CreateAssistantSession.mutate(
        None,
        agent,
        site_uuid=site.site.site_uuid,
        token=SESSION_TOKEN,
    )
    assert payload_error(session) is None
    return agent


# ---------------------------------------------------------------------------
# Case 1 — valid handoff.


def test_p0_02_fixture_valid_handoff(db_session):
    agent = _setup_active_config()

    prepared = PrepareLeadHandoff.mutate(
        None,
        agent,
        token=SESSION_TOKEN,
        consent_policy_version="consent-policy-v1",
        confirmed_payload={"name": "Lead", "email": "lead@example.com"},
        submission_key=SUBMISSION_KEY,
    )
    assert payload_error(prepared) is None, prepared

    submitting = RecordLeadHandoffOutcome.mutate(
        None,
        agent,
        handoff_uuid=prepared.lead_handoff.handoff_uuid,
        outcome="submitting",
        remote_receipt_reference=None,
        expected_revision=None,
    )
    assert payload_error(submitting) is None, submitting

    received = RecordLeadHandoffOutcome.mutate(
        None,
        agent,
        handoff_uuid=prepared.lead_handoff.handoff_uuid,
        outcome="received",
        remote_receipt_reference="mkt-receipt-1",
        expected_revision=None,
    )
    assert payload_error(received) is None, received
    assert received.lead_handoff.recovery_state == "Received"
    assert received.lead_handoff.remote_receipt_reference == "mkt-receipt-1"


# ---------------------------------------------------------------------------
# Case 2 — denied handoff (Marketing not certified).


def test_p0_02_fixture_denied_when_no_marketing_connection_is_recorded(db_session):
    create_tenant()
    operator = fake_info({**principal_context(roles=["operator"])})
    site = create_site(operator)
    cfg = put_config(operator, site.site.site_uuid)
    approver = fake_info({**principal_context(roles=["approver"])})

    activated = ActivateAssistantConfig.mutate(
        None,
        approver,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
        expected_revision=None,
    )
    assert payload_error(activated) == "CONFLICT"

    session = CreateAssistantSession.mutate(
        None,
        fake_info({**principal_context(user_id="agent:r1", roles=["agent"])}),
        site_uuid=site.site.site_uuid,
        token=SESSION_TOKEN,
    )
    assert payload_error(session) == "CONFLICT"


# ---------------------------------------------------------------------------
# Case 3 — duplicate handoff (same submission key, identical payload).


def test_p0_02_fixture_duplicate_handoff(db_session):
    agent = _setup_active_config()

    first = PrepareLeadHandoff.mutate(
        None,
        agent,
        token=SESSION_TOKEN,
        consent_policy_version="consent-policy-v1",
        confirmed_payload={"name": "Lead", "email": "lead@example.com"},
        submission_key=SUBMISSION_KEY,
    )
    assert payload_error(first) is None, first

    replay = PrepareLeadHandoff.mutate(
        None,
        agent,
        token=SESSION_TOKEN,
        consent_policy_version="consent-policy-v1",
        confirmed_payload={"name": "Lead", "email": "lead@example.com"},
        submission_key=SUBMISSION_KEY,
    )
    assert payload_error(replay) is None, replay
    assert replay.lead_handoff.submission_key == SUBMISSION_KEY
    assert replay.replayed is True


# ---------------------------------------------------------------------------
# Case 4 — conflicting handoff (same submission key, different payload).


def test_p0_02_fixture_conflicting_handoff(db_session):
    agent = _setup_active_config()

    first = PrepareLeadHandoff.mutate(
        None,
        agent,
        token=SESSION_TOKEN,
        consent_policy_version="consent-policy-v1",
        confirmed_payload={"name": "Lead", "email": "lead@example.com"},
        submission_key=SUBMISSION_KEY,
    )
    assert payload_error(first) is None, first

    conflict = PrepareLeadHandoff.mutate(
        None,
        agent,
        token=SESSION_TOKEN,
        consent_policy_version="consent-policy-v1",
        confirmed_payload={
            "name": "Different Lead",
            "email": "different@example.com",
        },
        submission_key=SUBMISSION_KEY,
    )
    assert payload_error(conflict) == "CONFLICT"


# ---------------------------------------------------------------------------
# Case 5 — pending handoff (lookup is inconclusive).


def test_p0_02_fixture_pending_handoff(db_session):
    agent = _setup_active_config()

    prepared = PrepareLeadHandoff.mutate(
        None,
        agent,
        token=SESSION_TOKEN,
        consent_policy_version="consent-policy-v1",
        confirmed_payload={"name": "Lead", "email": "lead@example.com"},
        submission_key=f"{SUBMISSION_KEY}-pending",
    )
    assert payload_error(prepared) is None, prepared

    submitting = RecordLeadHandoffOutcome.mutate(
        None,
        agent,
        handoff_uuid=prepared.lead_handoff.handoff_uuid,
        outcome="submitting",
        remote_receipt_reference=None,
        expected_revision=None,
    )
    assert payload_error(submitting) is None, submitting

    pending = RecordLeadHandoffOutcome.mutate(
        None,
        agent,
        handoff_uuid=prepared.lead_handoff.handoff_uuid,
        outcome="pending_reconciliation",
        remote_receipt_reference=None,
        expected_revision=None,
    )
    assert payload_error(pending) is None, pending
    assert pending.lead_handoff.recovery_state == "PendingReconciliation"
