# -*- coding: utf-8 -*-
"""S3-1 / S3-2 pilot operations (unit fixture, SQLite).

Covers the siteReadiness projection (recorded evidence only, open
gates by default), the operator-health aggregates, the paused job
registry, and the deterministic job functions — invocation effects,
non-invocation defaults, and idempotent reruns.

RLS certification still requires PostgreSQL (plan §9) and lives in
``tests/test_postgres_certification.py``.
"""
from __future__ import annotations

import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import orm

from website_management_engine.handlers.config import Config
from website_management_engine.models.postgresql import (
    AssistantSessionModel,
    LeadHandoffModel,
    OperationAttemptModel,
    OutboxEventModel,
)
from website_management_engine.models.repositories import get_repo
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
from website_management_engine.queries.site_readiness import (
    certified_capabilities,
    resolve_site_readiness,
)
from website_management_engine.rules import all_jobs, enabled_jobs
from website_management_engine.rules.handoff_retention import (
    apply_handoff_retention,
)
from website_management_engine.rules.receipt_reconciliation import (
    reconcile_pending_handoffs,
)
from website_management_engine.rules.session_expiry import (
    expire_due_sessions,
)
from website_management_engine.utils.errors import EngineError

from .conftest import fake_info

pytestmark = pytest.mark.unit

PARTITION = "ep1#part1"
CERTIFIED_EVIDENCE = {
    "capabilities": {
        "lead_intake_local_only": {
            "certified": True,
            "observed_at": "2026-12-10T00:00:00Z",
        }
    }
}


def payload_error(result):
    err = getattr(result, "error", None)
    if err is None:
        return None
    return err.code.value if hasattr(err.code, "value") else err.code


def _put_config(operator_info, site_uuid):
    return PutAssistantConfigVersion.mutate(
        None,
        operator_info,
        site_uuid=site_uuid,
        consent_policy_version="consent-v1",
        model_provider="provider-x",
        model_name="model-x",
        model_terms_version="terms-v1",
        knowledge_scope={"topics": ["product"]},
        allowed_lead_fields=["email"],
        session_expiry_policy={"session_ttl_seconds": 3600},
    )


def platform_admin(person_info):
    """The same person as a platform administrator, who alone creates tenants."""
    return SimpleNamespace(context={**person_info.context, "is_admin": True})


def seed_pilot(db_session, operator_info, agent_info, *, evidence=None):
    """One tenant + site + config + connection + session + handoff."""
    tenant = CreateTenant.mutate(
        None,
        platform_admin(operator_info),
        tenant_name="Acme",
        hmac_secret_ref="WME_TEST_HMAC_KEY",
    )
    assert payload_error(tenant) is None
    site = CreateSite.mutate(
        None, operator_info, origin="https://acme.example"
    )
    assert payload_error(site) is None
    site_uuid = site.site.site_uuid
    cfg = _put_config(operator_info, site_uuid)
    assert payload_error(cfg) is None
    config_uuid = cfg.assistant_config_version.config_version_uuid
    get_repo("marketing_connection").insert_update(
        operator_info,
        partition_key=PARTITION,
        connection_uuid="conn-1",
        site_uuid=site_uuid,
        mapped_endpoint="marketing.local",
        mapped_partition="mkt#part1",
        contract_version="1.0.0",
        allowed_operations=["local_only_intake"],
        readiness_evidence=evidence if evidence is not None else {},
        status="active",
        updated_by="op#1",
    )
    assert payload_error(
        ActivateAssistantConfig.mutate(
            None,
            operator_info,
            site_uuid=site_uuid,
            config_version_uuid=config_uuid,
        )
    ) is None
    session = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site_uuid, token="tok-e03"
    )
    assert payload_error(session) is None
    handoff = PrepareLeadHandoff.mutate(
        None,
        agent_info,
        token="tok-e03",
        consent_policy_version="consent-v1",
        confirmed_payload={"fields": {}, "revision": 1},
        submission_key="e03-submission-key",
    )
    assert payload_error(handoff) is None
    return SimpleNamespace(
        site_uuid=site_uuid,
        config_uuid=config_uuid,
        session_uuid=session.assistant_session.session_uuid,
        handoff_uuid=handoff.lead_handoff.handoff_uuid,
        submission_key=handoff.lead_handoff.submission_key,
    )


def seed_site_without_pilot(operator_info):
    tenant = CreateTenant.mutate(
        None,
        platform_admin(operator_info),
        tenant_name="Bare",
        hmac_secret_ref="WME_TEST_HMAC_KEY",
    )
    assert payload_error(tenant) is None
    site = CreateSite.mutate(
        None, operator_info, origin="https://bare.example"
    )
    assert payload_error(site) is None
    site_uuid = site.site.site_uuid
    cfg = _put_config(operator_info, site_uuid)
    assert payload_error(cfg) is None
    return site_uuid


def readiness(info, site_uuid):
    return resolve_site_readiness(info, site_id=site_uuid)


def move_to_submitting(agent_info, seeded):
    """Prepared -> Submitting only: a worker that stopped before an outcome."""
    first = RecordLeadHandoffOutcome.mutate(
        None,
        agent_info,
        handoff_uuid=seeded.handoff_uuid,
        outcome="submitting",
    )
    assert payload_error(first) is None


def move_to_pending(agent_info, seeded):
    """Prepared -> Submitting -> PendingReconciliation (plan §7 path)."""
    def revision():
        return int(
            get_repo("lead_handoff").get(
                partition_key=PARTITION, handoff_uuid=seeded.handoff_uuid
            )["revision"]
        )

    move_to_submitting(agent_info, seeded)
    pending = RecordLeadHandoffOutcome.mutate(
        None,
        agent_info,
        handoff_uuid=seeded.handoff_uuid,
        outcome="pending_reconciliation",
        expected_revision=revision(),
    )
    assert payload_error(pending) is None


def make_submitting_stale():
    row = (
        Config.db_session.query(LeadHandoffModel)
        .filter_by(partition_key=PARTITION)
        .first()
    )
    row.updated_at = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
        days=2
    )
    Config.db_session.commit()


def gate_names(result):
    return set(result.open_gates or [])


# ----------------------------------------------------------------------
# siteReadiness projection
# ----------------------------------------------------------------------


def test_readiness_defaults_to_open_gates(operator_info, agent_info, db_session):
    """Absent evidence is an explicit open gate — never green (plan §6)."""
    seeded = seed_pilot(db_session, operator_info, agent_info)
    result = readiness(operator_info, seeded.site_uuid)
    assert result.site_id == seeded.site_uuid
    assert result.config_version_state == "active"
    assert result.marketing_connection_state == "active"
    assert result.intake_certified is False
    assert "marketing-intake-certification" in gate_names(result)


def test_readiness_reports_missing_connection_and_draft_config(
    operator_info, db_session
):
    site_uuid = seed_site_without_pilot(operator_info)
    result = readiness(operator_info, site_uuid)
    assert result.config_version_state == "draft"
    assert result.marketing_connection_state == "missing"
    assert result.intake_certified is False
    gates = gate_names(result)
    assert "marketing-connection-missing" in gates
    assert "marketing-intake-certification" in gates
    assert "assistant-config-not-active" in gates
    assert result.pending_reconciliations == 0
    assert result.expired_sessions == 0


def test_intake_certified_only_by_recorded_evidence(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(
        db_session, operator_info, agent_info, evidence=CERTIFIED_EVIDENCE
    )
    result = readiness(operator_info, seeded.site_uuid)
    assert result.intake_certified is True
    assert gate_names(result).isdisjoint({"marketing-intake-certification"})
    assert result.marketing_connection_state == "active"


def test_blocked_connection_still_names_gates(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    get_repo("marketing_connection").insert_update(
        operator_info,
        partition_key=PARTITION,
        connection_uuid="conn-1",
        readiness_evidence={},
        status="blocked",
        updated_by="op#1",
    )
    result = readiness(operator_info, seeded.site_uuid)
    assert result.marketing_connection_state == "blocked"
    assert result.intake_certified is False
    assert "marketing-connection-blocked" in gate_names(result)
    assert "marketing-intake-certification" in gate_names(result)


def test_certified_capabilities_accepts_recorded_shapes():
    listed = {"capabilities": ["lead_intake_local_only"]}
    certified = {
        "capabilities": {
            "lead_intake_local_only": {"certified": True, "observed_at": "x"}
        }
    }
    asserted = {"lead_intake_local_only": {"certified": True}}
    for evidence in (listed, certified, asserted):
        assert certified_capabilities(evidence) == {"lead_intake_local_only"}
    assert certified_capabilities(None) == frozenset()
    assert certified_capabilities({}) == frozenset()
    assert (
        certified_capabilities({"readiness_note": "n/a", "capabilities": {}})
        == frozenset()
    )
    assert (
        certified_capabilities({"capabilities": {"x": {"certified": False}}})
        == frozenset()
    )
    # A falsy recorded contract_version disqualifies certification.
    assert certified_capabilities(certified, contract_version="") == frozenset()
    assert certified_capabilities(certified, contract_version="1.0.0") == {
        "lead_intake_local_only"
    }


def test_expired_and_pending_counts_do_not_drift_after_jobs(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    now = datetime.datetime.now(datetime.timezone.utc)
    get_repo("assistant_session").insert_update(
        operator_info,
        partition_key=PARTITION,
        session_uuid=seeded.session_uuid,
        expires_at=now - datetime.timedelta(hours=2),
        updated_by="op#1",
    )
    move_to_pending(agent_info, seeded)

    result = readiness(operator_info, seeded.site_uuid)
    assert result.expired_sessions == 1
    assert result.pending_reconciliations == 1
    # Terminal-but-valid (expired) stays counted after the expiry job.
    assert expire_due_sessions(now=now + datetime.timedelta(hours=1)) == {
        "checked": 1,
        "closed": 1,
    }
    after = readiness(operator_info, seeded.site_uuid)
    assert after.expired_sessions == 1
    assert after.pending_reconciliations == 1


def test_operator_health_counts_without_pii(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    monitoring_repo = get_repo("monitoring_event")
    attempt_repo = get_repo("operation_attempt")
    monitoring_repo.log_event(
        Config.db_session,
        partition_key=PARTITION,
        site_uuid=seeded.site_uuid,
        trigger="handoff_retry",
        subject_type="lead_handoff",
        subject=seeded.handoff_uuid,
        detail={"attempts": 3},
        actor={"principal": "scheduler:monitoring"},
    )
    attempt_repo.create_attempt(
        Config.db_session,
        partition_key=PARTITION,
        site_uuid=seeded.site_uuid,
        operation="lead_handoff.submit",
        subject_type="lead_handoff",
        subject_uuid=seeded.handoff_uuid,
        dedupe_key="submit#e03#1",
        deadline_at=datetime.datetime.now(datetime.timezone.utc)
        + datetime.timedelta(hours=1),
        actor={"principal": "agent:runtime-1"},
    )
    row = (
        Config.db_session.query(OperationAttemptModel)
        .filter_by(partition_key=PARTITION)
        .first()
    )
    row.status = "failed"
    row.updated_at = datetime.datetime.now(datetime.timezone.utc)
    Config.db_session.commit()

    result = readiness(operator_info, seeded.site_uuid)
    assert result.open_monitoring_events == 1
    assert result.recent_failed_attempts == 1
    # The readiness surface exposes counts only — no detail payload
    # attribute exists on the type for PII to surface through.
    assert not hasattr(result, "detail")


# ----------------------------------------------------------------------
# Job registry: paused by default
# ----------------------------------------------------------------------


def test_jobs_registered_paused_by_default():
    names = {spec.name for spec in all_jobs()}
    assert names == {
        "session-expiry",
        "handoff-retention",
        "receipt-reconciliation",
    }
    assert all(spec.enabled is False for spec in all_jobs())
    assert not enabled_jobs()


# ----------------------------------------------------------------------
# Jobs: deterministic invocation effects, idempotent reruns
# ----------------------------------------------------------------------


def test_session_expiry_job_non_invocation_and_idempotent_run(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    now = datetime.datetime.now(datetime.timezone.utc)
    get_repo("assistant_session").insert_update(
        operator_info,
        partition_key=PARTITION,
        expires_at=now - datetime.timedelta(minutes=5),
        session_uuid=seeded.session_uuid,
        updated_by="op#1",
    )
    # Without an explicit invocation nothing changes (PAUSED default).
    row = (
        Config.db_session.query(AssistantSessionModel)
        .filter_by(partition_key=PARTITION)
        .first()
    )
    assert row.status == "active"
    assert expire_due_sessions(now=now) == {"checked": 1, "closed": 1}
    assert row.status == "expired"
    # Second run over unchanged data: idempotent, closes nothing.
    assert expire_due_sessions(now=now) == {"checked": 0, "closed": 0}


def test_retention_job_flags_via_outbox_idempotently(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    submitted = RecordLeadHandoffOutcome.mutate(
        None,
        agent_info,
        handoff_uuid=seeded.handoff_uuid,
        outcome="submitting",
        expected_revision=0,
    )
    assert payload_error(submitted) is None
    recorded = RecordLeadHandoffOutcome.mutate(
        None,
        agent_info,
        handoff_uuid=seeded.handoff_uuid,
        outcome="received",
        remote_receipt_reference="mkt-receipt-1",
        expected_revision=1,
    )
    assert payload_error(recorded) is None
    old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
        days=400
    )
    row = (
        Config.db_session.query(LeadHandoffModel)
        .filter_by(partition_key=PARTITION)
        .first()
    )
    row.updated_at = old
    Config.db_session.commit()

    assert apply_handoff_retention() == {"reviewed": 1, "flagged": 1}
    outbox_rows = (
        Config.db_session.query(OutboxEventModel)
        .filter_by(operation="lead_handoff.retention_window_open")
        .all()
    )
    assert len(outbox_rows) == 1
    # No contact PII in the flag payload: identifiers, fingerprint,
    # states only.
    payload = outbox_rows[0].payload
    assert payload["handoff_uuid"] == seeded.handoff_uuid
    assert "visitor" not in str(payload)
    # Idempotent: the deduped re-run flags nothing new.
    assert apply_handoff_retention() == {"reviewed": 1, "flagged": 0}
    assert (
        Config.db_session.query(OutboxEventModel)
        .filter_by(operation="lead_handoff.retention_window_open")
        .count()
        == 1
    )


def test_reconciliation_records_found_receipt_from_original_key(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_pending(agent_info, seeded)
    calls = []

    def lookup(handoff, connection):
        assert handoff["submission_key"] == "e03-submission-key"
        assert connection["mapped_endpoint"] == "marketing.local"
        calls.append(handoff["submission_key"])
        return {
            "outcome": "received",
            "remote_receipt_reference": "mkt-receipt-2",
        }

    summary = reconcile_pending_handoffs(lookup=lookup)
    assert calls == ["e03-submission-key"]
    assert summary == {
        "reviewed": 1,
        "received": 1,
        "failed": 0,
        "still_pending": 0,
        "stale_submitting": 0,
    }
    handoff = get_repo("lead_handoff").get(
        partition_key=PARTITION, handoff_uuid=seeded.handoff_uuid
    )
    assert handoff["recovery_state"] == "Received"
    assert handoff["remote_receipt_reference"] == "mkt-receipt-2"
    # The original key survives reconciliation: never re-minted.
    assert handoff["submission_key"] == seeded.submission_key
    assert reconcile_pending_handoffs(lookup=lookup)["reviewed"] == 0


def test_reconciliation_without_certified_lookup_changes_nothing(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_pending(agent_info, seeded)
    # No lookup: the sweep reports and invents nothing (E-03 exit gate).
    assert reconcile_pending_handoffs() == {
        "reviewed": 1,
        "received": 0,
        "failed": 0,
        "still_pending": 1,
        "stale_submitting": 0,
    }
    handoff = get_repo("lead_handoff").get(
        partition_key=PARTITION, handoff_uuid=seeded.handoff_uuid
    )
    assert handoff["recovery_state"] == "PendingReconciliation"


def test_reconciliation_rejects_unknown_verdict(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_pending(agent_info, seeded)
    with pytest.raises(EngineError):
        reconcile_pending_handoffs(lookup=lambda handoff, connection: "maybe")


def test_sweep_recovers_a_stale_submitting_handoff_with_one_lookup(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_submitting(agent_info, seeded)
    make_submitting_stale()
    calls = []

    def lookup(handoff, connection):
        calls.append(handoff["submission_key"])
        return {"outcome": "received", "remote_receipt_reference": "mkt-receipt-3"}

    summary = reconcile_pending_handoffs(lookup=lookup)
    handoff = get_repo("lead_handoff").get(
        partition_key=PARTITION, handoff_uuid=seeded.handoff_uuid
    )
    assert calls == ["e03-submission-key"]
    assert summary == {
        "reviewed": 1,
        "received": 1,
        "failed": 0,
        "still_pending": 0,
        "stale_submitting": 1,
    }
    assert handoff["recovery_state"] == "Received"
    assert handoff["remote_receipt_reference"] == "mkt-receipt-3"
    assert reconcile_pending_handoffs(lookup=lookup)["reviewed"] == 0
    assert handoff["submission_key"] == seeded.submission_key


def test_sweep_parks_a_stale_submitting_handoff_when_the_lookup_is_inconclusive(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_submitting(agent_info, seeded)
    make_submitting_stale()
    calls = []

    def lookup(handoff, connection):
        calls.append(handoff["submission_key"])
        return "pending"

    summary = reconcile_pending_handoffs(lookup=lookup)
    handoff = get_repo("lead_handoff").get(
        partition_key=PARTITION, handoff_uuid=seeded.handoff_uuid
    )
    assert calls == ["e03-submission-key"]
    assert summary == {
        "reviewed": 1,
        "received": 0,
        "failed": 0,
        "still_pending": 1,
        "stale_submitting": 1,
    }
    assert handoff["recovery_state"] == "PendingReconciliation"


def test_sweep_leaves_a_recent_submitting_handoff_alone(
    operator_info, agent_info, db_session
):
    seeded = seed_pilot(db_session, operator_info, agent_info)
    move_to_submitting(agent_info, seeded)
    calls = []

    def lookup(handoff, connection):
        calls.append(handoff["submission_key"])
        return "received"

    summary = reconcile_pending_handoffs(lookup=lookup)
    handoff = get_repo("lead_handoff").get(
        partition_key=PARTITION, handoff_uuid=seeded.handoff_uuid
    )
    assert calls == []
    assert summary == {
        "reviewed": 0,
        "received": 0,
        "failed": 0,
        "still_pending": 0,
        "stale_submitting": 0,
    }
    assert handoff["recovery_state"] == "Submitting"


# ----------------------------------------------------------------------
# Restart persistence: commit + fresh session read-back
# ----------------------------------------------------------------------


def test_committed_job_state_reads_back_from_fresh_session(
    operator_info, agent_info, db_session
):
    """Stop-start semantics without a container restart: the job's
    committed rows are visible to a brand-new session over the same
    engine. NOTE honestly: a live container restart/restore WITH
    Marketing-local evidence is the E-03 exit gate (S0-4) and is
    outside this wave."""
    seeded = seed_pilot(db_session, operator_info, agent_info)
    now = datetime.datetime.now(datetime.timezone.utc)
    get_repo("assistant_session").insert_update(
        operator_info,
        partition_key=PARTITION,
        session_uuid=seeded.session_uuid,
        expires_at=now - datetime.timedelta(minutes=1),
        updated_by="op#1",
    )
    assert expire_due_sessions(now=now)["closed"] == 1
    Config.db_session.commit()

    new_session = orm.sessionmaker(bind=Config.db_session.get_bind())()
    try:
        row = (
            new_session.query(AssistantSessionModel)
            .filter_by(partition_key=PARTITION)
            .first()
        )
        assert row.status == "expired"
        assert row.expired_at is not None
    finally:
        new_session.close()


def test_readiness_requires_gateway_context(db_session):
    with pytest.raises(EngineError):
        resolve_site_readiness(fake_info({}), site_id="whatever")
