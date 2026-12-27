# -*- coding: utf-8 -*-
"""Guarded mutations end to end against in-memory SQLite.

**LIMIT (plan §9):** these tests verify guard logic, state machines and
repository writes; SQLite has no row-level security, so nothing here
certifies RLS, cross-tenant isolation under PostgreSQL, or policy
installation. Those are S1-1 acceptance gates against real PostgreSQL
under a constrained runtime role, which this environment cannot
provide."""
from __future__ import annotations

import json

import pytest

from website_management_engine.handlers.config import Config
from website_management_engine.mutations.activate_assistant_config import (
    ActivateAssistantConfig,
)
from website_management_engine.mutations.assistant_session import (
    CreateAssistantSession,
    ExpireAssistantSession,
)
from website_management_engine.mutations.create_site import CreateSite
from website_management_engine.mutations.create_tenant import CreateTenant
from website_management_engine.mutations.lead_handoff import (
    PrepareLeadHandoff,
    ReconcileLeadHandoff,
    RecordLeadHandoffOutcome,
)
from website_management_engine.mutations.put_assistant_config_version import (
    PutAssistantConfigVersion,
)
from website_management_engine.models.postgresql.lead_handoff import (
    LeadHandoffModel,
)
from website_management_engine.models.repositories import get_repo
from website_management_engine.models.repositories.site_repo import (
    activate_config,
)
from website_management_engine.queries.site import resolve_site
from website_management_engine.types.site import SiteType
from website_management_engine.utils.errors import EngineError

pytestmark = pytest.mark.sqlite_only


def payload_error(result):
    err = getattr(result, "error", None)
    if err is None:
        return None
    return err.code.value if hasattr(err.code, "value") else err.code


def create_tenant(info=None):
    from website_management_engine.tests.conftest import (
        fake_info,
        principal_context,
    )

    info = info or fake_info(principal_context())
    return CreateTenant.mutate(
        None,
        fake_info({**info.context, "is_admin": True}),
        tenant_name="Acme",
        hmac_secret_ref="WME_TEST_HMAC_KEY",
    )


def create_site(info, origin="https://acme.example"):
    return CreateSite.mutate(None, info, origin=origin)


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


def seed_connection(partition, site_uuid, info):
    repo = get_repo("marketing_connection")
    repo.insert_update(
        info,
        partition_key=partition,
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
    return repo.get(
        partition_key=partition, connection_uuid="conn-1"
    )


def test_create_tenant_and_idempotent_replay(operator_info, db_session):
    result = create_tenant(operator_info)
    assert payload_error(result) is None
    assert result.tenant.partition_key == "ep1#part1"
    replay = create_tenant(operator_info)
    assert payload_error(replay) is None
    assert replay.replayed is True


def test_create_site_requires_operator(agent_info):
    result = CreateSite.mutate(None, agent_info, origin="https://x.example")
    assert payload_error(result) == "FORBIDDEN"


def test_create_site_conflict_without_tenant(operator_info, db_session):
    result = CreateSite.mutate(None, operator_info, origin="https://x.example")
    assert payload_error(result) == "CONFLICT"


def test_activation_blocked_without_marketing_gate(operator_info, approver_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    assert payload_error(site) is None
    cfg = put_config(operator_info, site.site.site_uuid)
    assert payload_error(cfg) is None
    result = ActivateAssistantConfig.mutate(
        None,
        approver_info,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    assert payload_error(result) == "CONFLICT"


def test_editor_cannot_activate(editor_info, operator_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    cfg = put_config(operator_info, site.site.site_uuid)
    result = ActivateAssistantConfig.mutate(
        None,
        editor_info,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    assert payload_error(result) == "FORBIDDEN"


def test_activation_sets_pointer_and_retires_previous(operator_info, approver_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    site_uuid = site.site.site_uuid
    seed_connection("ep1#part1", site_uuid, operator_info)
    v1 = put_config(operator_info, site_uuid)
    activated = ActivateAssistantConfig.mutate(
        None,
        approver_info,
        site_uuid=site_uuid,
        config_version_uuid=v1.assistant_config_version.config_version_uuid,
    )
    assert payload_error(activated) is None
    assert activated.replayed is False
    assert (
        activated.site.active_config_version_uuid
        == v1.assistant_config_version.config_version_uuid
    )
    # Re-activation replays.
    again = ActivateAssistantConfig.mutate(
        None,
        approver_info,
        site_uuid=site_uuid,
        config_version_uuid=v1.assistant_config_version.config_version_uuid,
    )
    assert again.replayed is True

    v2 = put_config(operator_info, site_uuid)
    switched = ActivateAssistantConfig.mutate(
        None,
        approver_info,
        site_uuid=site_uuid,
        config_version_uuid=v2.assistant_config_version.config_version_uuid,
    )
    assert payload_error(switched) is None
    assert activated.site.active_config_version_uuid != (
        switched.site.active_config_version_uuid
    )
    from website_management_engine.models.postgresql import (
        AssistantConfigVersionModel,
    )

    row = (
        db_session.query(AssistantConfigVersionModel)
        .filter_by(config_version_uuid=v1.assistant_config_version.config_version_uuid)
        .first()
    )
    assert row.status == "retired"


def test_activation_cas_mismatch_is_stale_subject(operator_info, approver_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    seed_connection("ep1#part1", site.site.site_uuid, operator_info)
    cfg = put_config(operator_info, site.site.site_uuid)
    result = ActivateAssistantConfig.mutate(
        None,
        approver_info,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
        expected_revision=99,
    )
    assert payload_error(result) == "STALE_SUBJECT"


def test_session_requires_active_config(operator_info, agent_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    cfg = put_config(operator_info, site.site.site_uuid)
    result = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site.site.site_uuid, token="tok-1"
    )
    assert payload_error(result) == "CONFLICT"
    seed_connection("ep1#part1", site.site.site_uuid, operator_info)
    activate_result = ActivateAssistantConfig.mutate(
        None,
        operator_info,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    assert payload_error(activate_result) is None
    session = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site.site.site_uuid, token="tok-1"
    )
    assert payload_error(session) is None
    assert session.assistant_session.token_hash != "tok-1"
    replay = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site.site.site_uuid, token="tok-1"
    )
    assert replay.replayed is True


def test_site_read_serializes_the_active_version(operator_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    cfg = put_config(operator_info, site.site.site_uuid)
    seed_connection("ep1#part1", site.site.site_uuid, operator_info)
    activate = ActivateAssistantConfig.mutate(
        None,
        operator_info,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    assert payload_error(activate) is None

    row = resolve_site(operator_info, site_uuid=site.site.site_uuid)

    encoded = SiteType.active_assistant_config_version.serialize(
        row.active_assistant_config_version
    )
    assert json.loads(encoded)["config_version_uuid"] == (
        cfg.assistant_config_version.config_version_uuid
    )


def test_session_expiry_idempotent(operator_info, agent_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    cfg = put_config(operator_info, site.site.site_uuid)
    seed_connection("ep1#part1", site.site.site_uuid, operator_info)
    ActivateAssistantConfig.mutate(
        None,
        operator_info,
        site_uuid=site.site.site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    session = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site.site.site_uuid, token="tok-2"
    )
    expired = ExpireAssistantSession.mutate(
        None, agent_info, session_uuid=session.assistant_session.session_uuid
    )
    assert payload_error(expired) is None
    again = ExpireAssistantSession.mutate(
        None, agent_info, session_uuid=session.assistant_session.session_uuid
    )
    assert payload_error(again) is None
    assert again.replayed is True


def test_prepare_handoff_replay_and_payload_conflict(
    operator_info, agent_info, db_session
):
    create_tenant(operator_info)
    site = create_site(operator_info)
    site_uuid = site.site.site_uuid
    cfg = put_config(operator_info, site_uuid)
    seed_connection("ep1#part1", site_uuid, operator_info)
    ActivateAssistantConfig.mutate(
        None, operator_info, site_uuid=site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    session = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site_uuid, token="tok-3"
    )
    assert payload_error(session) is None
    token = "tok-3"
    confirmed = {"fields": {"summary": "visitor confirmed"}, "revision": 1}

    first = PrepareLeadHandoff.mutate(
        None,
        agent_info,
        token=token,
        consent_policy_version="consent-v1",
        confirmed_payload=confirmed,
    )
    assert payload_error(first) is None
    assert first.replayed is False
    assert first.lead_handoff.recovery_state == "Prepared"

    # Exact retry: same key, same payload -> idempotent replay.
    retry = PrepareLeadHandoff.mutate(
        None,
        agent_info,
        token=token,
        consent_policy_version="consent-v1",
        confirmed_payload=confirmed,
        submission_key=first.lead_handoff.submission_key,
    )
    assert retry.replayed is True
    assert (
        retry.lead_handoff.handoff_uuid == first.lead_handoff.handoff_uuid
    )

    # Same key, changed payload -> structured CONFLICT.
    conflict = PrepareLeadHandoff.mutate(
        None,
        agent_info,
        token=token,
        consent_policy_version="consent-v1",
        confirmed_payload={"fields": {"summary": "changed"}, "revision": 1},
        submission_key=first.lead_handoff.submission_key,
    )
    assert payload_error(conflict) == "CONFLICT"

    # The fingerprint is stored; the payload itself is not.
    row = (
        db_session.query(LeadHandoffModel)
        .filter_by(handoff_uuid=first.lead_handoff.handoff_uuid)
        .first()
    )
    assert row.confirmed_payload_hmac
    assert "summary" not in row.confirmed_payload_hmac


def test_outcome_transitions_and_atomic_evidence(
    operator_info, agent_info, db_session
):
    from website_management_engine.models.postgresql import (
        OutboxEventModel,
        StateTransitionModel,
    )

    create_tenant(operator_info)
    site = create_site(operator_info)
    site_uuid = site.site.site_uuid
    cfg = put_config(operator_info, site_uuid)
    seed_connection("ep1#part1", site_uuid, operator_info)
    ActivateAssistantConfig.mutate(
        None, operator_info, site_uuid=site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    session = CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site_uuid, token="tok-4"
    )
    prepared = PrepareLeadHandoff.mutate(
        None, agent_info, token="tok-4",
        consent_policy_version="consent-v1",
        confirmed_payload={"n": 1},
    )
    handoff_uuid = prepared.lead_handoff.handoff_uuid

    submitting = RecordLeadHandoffOutcome.mutate(
        None, agent_info, handoff_uuid=handoff_uuid, outcome="submitting"
    )
    assert payload_error(submitting) is None

    pending = RecordLeadHandoffOutcome.mutate(
        None, agent_info, handoff_uuid=handoff_uuid,
        outcome="pending_reconciliation"
    )
    assert payload_error(pending) is None

    # Received without a receipt reference conflicts (plan §6).
    no_receipt = RecordLeadHandoffOutcome.mutate(
        None, agent_info, handoff_uuid=handoff_uuid, outcome="received"
    )
    assert payload_error(no_receipt) == "CONFLICT"

    invalid = RecordLeadHandoffOutcome.mutate(
        None, agent_info, handoff_uuid=handoff_uuid, outcome="cancel"
    )
    assert payload_error(invalid) == "CONFLICT"

    reconciled = ReconcileLeadHandoff.mutate(
        None, agent_info, handoff_uuid=handoff_uuid,
        receipt_found=True, remote_receipt_reference="rcpt-9",
    )
    assert payload_error(reconciled) is None
    assert reconciled.lead_handoff.recovery_state == "Received"

    transitions = (
        db_session.query(StateTransitionModel)
        .filter_by(partition_key="ep1#part1")
        .filter(StateTransitionModel.entity_uuid == handoff_uuid)
        .order_by(StateTransitionModel.created_at.asc())
        .all()
    )
    assert [t.to_state for t in transitions] == [
        "Prepared", "Submitting", "PendingReconciliation", "Received",
    ]
    events = (
        db_session.query(OutboxEventModel)
        .filter_by(partition_key="ep1#part1")
        .all()
    )
    operations = {e.operation for e in events}
    assert {"lead_handoff.prepared", "lead_handoff.Received"} <= operations
    payloads = [e.payload for e in events]
    for payload in payloads:
        assert "confirmed_fields" not in payload


def test_reconcile_inconclusive_stays_pending(operator_info, agent_info, db_session):
    create_tenant(operator_info)
    site = create_site(operator_info)
    site_uuid = site.site.site_uuid
    cfg = put_config(operator_info, site_uuid)
    seed_connection("ep1#part1", site_uuid, operator_info)
    ActivateAssistantConfig.mutate(
        None, operator_info, site_uuid=site_uuid,
        config_version_uuid=cfg.assistant_config_version.config_version_uuid,
    )
    CreateAssistantSession.mutate(
        None, agent_info, site_uuid=site_uuid, token="tok-5"
    )
    prepared = PrepareLeadHandoff.mutate(
        None, agent_info, token="tok-5",
        consent_policy_version="consent-v1", confirmed_payload={"n": 1},
    )
    handoff_uuid = prepared.lead_handoff.handoff_uuid
    RecordLeadHandoffOutcome.mutate(
        None, agent_info, handoff_uuid=handoff_uuid, outcome="submitting"
    )
    RecordLeadHandoffOutcome.mutate(
        None, agent_info, handoff_uuid=handoff_uuid,
        outcome="pending_reconciliation"
    )
    inconclusive = ReconcileLeadHandoff.mutate(
        None, agent_info, handoff_uuid=handoff_uuid
    )
    assert payload_error(inconclusive) == "PENDING_RECONCILIATION"

    reconcile_on_new = ReconcileLeadHandoff.mutate(
        None, agent_info, handoff_uuid=handoff_uuid, receipt_found=False,
    )
    assert payload_error(reconcile_on_new) is None
    assert reconcile_on_new.lead_handoff.recovery_state == "Failed"

    # Reconcile only applies to PendingReconciliation.
    wrong_state = ReconcileLeadHandoff.mutate(
        None, agent_info, handoff_uuid=handoff_uuid, receipt_found=True,
        remote_receipt_reference="rcpt-x",
    )
    assert payload_error(wrong_state) == "CONFLICT"


def test_handoff_columns_carry_no_pii():
    columns = {c.name for c in LeadHandoffModel.__table__.columns}
    assert columns == {
        "partition_key", "handoff_uuid", "session_uuid", "site_uuid",
        "marketing_connection_uuid", "submission_key",
        "confirmed_payload_hmac", "consent_policy_version",
        "remote_receipt_reference", "recovery_state", "revision",
        "created_by", "created_at", "updated_by", "updated_at",
    }
    assert not any(
        s in " ".join(columns).lower()
        for s in ("email", "phone", "address", "transcript", "name")
    )



def test_outbox_appends_dedupe_in_open_transaction(
    operator_info, db_session
):
    """append_outbox inserts without committing; the mutation's single
    commit carries the domain row, the audit row and the outbox row
    together (documented via OutboxEventPGRepository.append_outbox)."""
    from website_management_engine.models.postgresql import OutboxEventModel
    from website_management_engine.models.repositories.outbox_event_repo import (
        OutboxEventPGRepository,
    )

    actor = {
        "principal": "op#1",
        "kind": "person",
        "partition_key": "ep1#part1",
        "roles": ["operator"],
        "on_behalf_of": None,
    }
    repo = OutboxEventPGRepository()
    row1 = repo.append_outbox(
        db_session,
        partition_key="ep1#part1",
        site_uuid=None,
        operation="lead_handoff.Prepared",
        subject_type="lead_handoff",
        subject_uuid="handoff-x",
        payload={"submission_key": "k1"},
        actor=actor,
    )
    row2 = repo.append_outbox(
        db_session,
        partition_key="ep1#part1",
        site_uuid=None,
        operation="lead_handoff.Prepared",
        subject_type="lead_handoff",
        subject_uuid="handoff-x",
        payload={"submission_key": "k1"},
        actor=actor,
    )
    db_session.flush()
    assert row1.event_uuid == row2.event_uuid
    assert (
        db_session.query(OutboxEventModel)
        .filter_by(partition_key="ep1#part1")
        .count()
        == 1
    )

