# -*- coding: utf-8 -*-
"""E-06 release integrity unit tests (SQLite-backed logic only; RLS
certification lives in test_postgres_certification.py).

Covers: freeze validation + content-hash dedupe + replay, the
authorization chain through the v0.3 decision surface
(recordContentDecision binds the exact manifest hash), fenced deploy
claims (begin/renew/complete with fence tokens, E-OPS-01 stale-fence
semantics: an expired lease plus an unknown outcome parks the run in
pending_reconciliation and never auto-marks the write failed), and
signed append-only provider observations with observation-hash replay
protection."""
from __future__ import annotations

import datetime
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from website_management_engine.models.postgresql import (
    DeploymentTargetModel,
    ReleaseItemModel,
    ReleaseManifestModel,
    TenantModel,
)
from website_management_engine.mutations.release import (
    AppendProviderDeployment,
    BeginDeployRun,
    CompleteDeployRun,
    FreezeReleaseManifest,
    RenewDeployLease,
)
from website_management_engine.mutations.record_content_decision import (
    RecordContentDecision,
)
from website_management_engine.utils.crypto import hmac_payload

pytestmark = pytest.mark.unit

PARTITION = "ep1#part1"
SECRET_KEY = b"test-tenant-hmac-key"


def _info(user_id="op#1", roles=("operator",)):
    context = {
        "partition_key": PARTITION,
        "user_id": user_id,
        "roles": list(roles),
    }
    return SimpleNamespace(context=context)


def _approver_info():
    return _info(user_id="ap#1", roles=("approver",))


def err_code(result):
    assert result.error is not None, "expected a structured error payload"
    return getattr(result.error.code, "name", str(result.error.code))


def _seed_target(db_session, site_uuid="site1"):
    target_uuid = uuid4().hex
    db_session.add(
        DeploymentTargetModel(
            partition_key=PARTITION,
            target_uuid=target_uuid,
            site_uuid=site_uuid,
            provider="ftp",
            account_ref=f"acct-{target_uuid[:8]}",
            status="authorized",
            revision=0,
            created_by="op#1",
            updated_by="op#1",
        )
    )
    db_session.commit()
    return target_uuid


def _seed_tenant(db_session):
    db_session.add(
        TenantModel(
            partition_key=PARTITION,
            tenant_uuid=uuid4().hex,
            tenant_name="acme-corp",
            gateway_endpoint_id="ep1",
            gateway_part_id="part1",
            status="active",
            hmac_secret_ref="test-secret-ref",
            revision=0,
            created_by="op#1",
            updated_by="op#1",
        )
    )
    db_session.commit()


def _item(subject_hash=None, exact_version="v1", **only):
    if only:
        return only
    return {
        "item_type": "content_version",
        "subject_uuid": uuid4().hex,
        "subject_hash": subject_hash or ("a" * 64),
        "exact_version": exact_version,
    }


def _freeze(info, target_uuid, **overrides):
    items = overrides.pop("items", None) or [_item()]
    return FreezeReleaseManifest.mutate(
        None,
        info,
        site_uuid=overrides.pop("site_uuid", "site1"),
        title=overrides.pop("title", "Release one"),
        target_uuid=target_uuid,
        items=[json.dumps(i) for i in items],
        **overrides,
    )


def _manifests(db_session):
    return (
        db_session.query(ReleaseManifestModel)
        .filter_by(partition_key=PARTITION)
        .all()
    )


def _decide(db_session, manifest_hash):
    """Approve the frozen manifest through the frozen v0.3 surface."""
    request_uuid = db_session.execute(
        text(
            "SELECT request_uuid FROM wme_decision_requests "
            "WHERE subject_type = 'release_manifest' LIMIT 1"
        )
    ).scalar()
    result = RecordContentDecision.mutate(
        None,
        _approver_info(),
        request_uuid=request_uuid,
        action="approve",
        subject_hash=manifest_hash,
    )
    assert result.error is None, result.error


def _begin(info, manifest_uuid, expected_hash):
    return BeginDeployRun.mutate(
        None,
        info,
        manifest_uuid=manifest_uuid,
        expected_manifest_hash=expected_hash,
    )


def _authorized_run(db_session, target_uuid):
    """Freeze -> human approve -> fenced begin, end to end."""
    frozen = _freeze(_info(), target_uuid)
    assert frozen.error is None, frozen.error
    manifest = frozen.release_manifest
    _decide(db_session, manifest.manifest_hash)
    run = _begin(_info(), manifest.manifest_uuid, manifest.manifest_hash)
    assert run.error is None, run.error
    return manifest, run.deploy_run


@pytest.fixture()
def target(db_session):
    return _seed_target(db_session)


def test_freeze_rejects_incomplete_item_bindings(db_session, target):
    result = _freeze(
        _info(),
        target,
        items=[{"item_type": "content_version", "subject_uuid": uuid4().hex}],
    )
    assert err_code(result) == "CONFLICT"
    assert "exact-version binding" in result.error.message
    bad_hash = _freeze(_info(), target, items=[_item(subject_hash="xyz")])
    assert err_code(bad_hash) == "CONFLICT"
    assert _manifests(db_session) == []


def test_freeze_rejects_unauthorized_target_for_site(db_session, target):
    missing = _freeze(_info(), uuid4().hex)
    assert err_code(missing) == "TENANT_SCOPE_INVALID"
    other_target = _seed_target(db_session, site_uuid="site2")
    result = _freeze(_info(), other_target, site_uuid="site3")
    assert err_code(result) == "FORBIDDEN"
    assert _manifests(db_session) == []




def test_freeze_freezes_immutably_replays_and_appends_check(db_session, target):
    items = [_item()]
    result = _freeze(_info(), target, items=items)
    assert result.error is None, result.error
    assert result.replayed is False
    manifest = result.release_manifest
    assert manifest.status == "frozen"
    assert len(manifest.manifest_hash) == 64
    rows = (
        db_session.query(ReleaseItemModel)
        .filter_by(partition_key=PARTITION, manifest_uuid=manifest.manifest_uuid)
        .all()
    )
    assert len(rows) == 1
    assert rows[0].exact_version == "v1"
    checks = db_session.execute(
        text(
            "SELECT check_type, status FROM wme_check_runs "
            "WHERE manifest_uuid = :m"
        ),
        {"m": manifest.manifest_uuid},
    ).fetchall()
    assert checks == [("manifest_integrity", "passed")]
    replay = _freeze(_info(), target, items=items)
    assert replay.error is None
    assert replay.replayed is True
    assert replay.release_manifest.manifest_uuid == manifest.manifest_uuid
    assert replay.release_manifest.manifest_hash == manifest.manifest_hash
    assert len(_manifests(db_session)) == 1


def test_begin_requires_decision_and_exact_hash(db_session, target):
    frozen = _freeze(_info(), target)
    manifest = frozen.release_manifest
    stale = _begin(_info(), manifest.manifest_uuid, "0" * 64)
    assert err_code(stale) == "STALE_SUBJECT"
    forbidden = _begin(_info(), manifest.manifest_uuid, manifest.manifest_hash)
    assert err_code(forbidden) == "FORBIDDEN"
    _decide(db_session, manifest.manifest_hash)
    ok = _begin(_info(), manifest.manifest_uuid, manifest.manifest_hash)
    assert ok.error is None, ok.error
    assert ok.replayed is False
    assert len(ok.deploy_run.fence_token) == 64
    assert ok.deploy_run.status == "running"
    replay = _begin(_info(), manifest.manifest_uuid, manifest.manifest_hash)
    assert replay.error is None
    assert replay.replayed is True
    assert replay.deploy_run.deploy_run_uuid == ok.deploy_run.deploy_run_uuid
    assert replay.deploy_run.fence_token is None


def test_edited_items_freeze_to_new_hash_and_stay_unauthorized(
    db_session, target
):
    frozen = _freeze(_info(), target)
    first_hash = frozen.release_manifest.manifest_hash
    _decide(db_session, first_hash)
    # The same subject with a different exact version freezes to a
    # different manifest hash.
    second = _freeze(_info(), target, items=[_item(exact_version="v2")])
    assert second.error is None
    assert second.replayed is False
    assert second.release_manifest.manifest_hash != first_hash
    # The prior approval bound the old hash; the edited manifest has no
    # decision of its own, so deploy refuses.
    denied = _begin(
        _info(),
        second.release_manifest.manifest_uuid,
        second.release_manifest.manifest_hash,
    )
    assert err_code(denied) == "FORBIDDEN"


def test_fenced_lease_renewal_and_completion(db_session, target):
    manifest, run = _authorized_run(db_session, target)

    wrong = RenewDeployLease.mutate(
        None, _info(), deploy_run_uuid=run.deploy_run_uuid, fence_token="f" * 64
    )
    assert err_code(wrong) == "FORBIDDEN"
    renewed = RenewDeployLease.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
    )
    assert renewed.error is None, renewed.error
    assert renewed.deploy_run.lease_expires_at > run.lease_expires_at

    wrong_complete = CompleteDeployRun.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token="f" * 64,
        outcome="completed",
    )
    assert err_code(wrong_complete) == "FORBIDDEN"

    finished = CompleteDeployRun.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        outcome="completed",
        evidence={"url": "https://cdn.example/1"},
    )
    assert finished.error is None, finished.error
    assert finished.deploy_run.status == "completed"
    assert finished.deploy_run.outcome == "completed"
    replay_outcome = CompleteDeployRun.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        outcome="completed",
    )
    assert replay_outcome.error is None
    assert replay_outcome.deploy_run.outcome == "completed"
    changed = CompleteDeployRun.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        outcome="failed",
    )
    assert err_code(changed) == "CONFLICT"


def test_unknown_outcome_parks_pending_reconciliation(db_session, target):
    manifest, run = _authorized_run(db_session, target)
    result = CompleteDeployRun.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        outcome="unknown",
    )
    assert result.error is None, result.error
    assert result.deploy_run.status == "pending_reconciliation"
    assert result.deploy_run.outcome is None


def test_expired_lease_surfaces_reconciliation_not_failure(db_session, target):
    manifest, run = _authorized_run(db_session, target)
    db_session.execute(
        text(
            "UPDATE wme_deploy_runs SET lease_expires_at = :t "
            "WHERE deploy_run_uuid = :u"
        ),
        {
            "t": datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(seconds=5),
            "u": run.deploy_run_uuid,
        },
    )
    db_session.commit()
    # Even a confident completion claim from the stale worker cannot
    # mark the run completed or failed (plan §7, E-OPS-01).
    result = CompleteDeployRun.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        outcome="completed",
    )
    assert result.error is None, result.error
    assert result.deploy_run.status == "pending_reconciliation"
    assert result.deploy_run.outcome is None
    stored = db_session.execute(
        text(
            "SELECT status, outcome FROM wme_deploy_runs "
            "WHERE deploy_run_uuid = :u"
        ),
        {"u": run.deploy_run_uuid},
    ).fetchall()
    assert stored == [("pending_reconciliation", None)]


def test_provider_observation_signature_and_replay(db_session, target):
    _seed_tenant(db_session)
    manifest, run = _authorized_run(db_session, target)
    observation = {"url": "https://cdn.example/1", "bytes": 42, "status": 201}
    signature = hmac_payload(SECRET_KEY, observation)

    bad = AppendProviderDeployment.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        observation=observation,
        signature="0" * 64,
    )
    assert err_code(bad) == "FORBIDDEN"
    assert (
        db_session.execute(text("SELECT COUNT(*) FROM wme_provider_deployments"))
        .scalar()
        == 0
    )
    assert (
        db_session.execute(text("SELECT COUNT(*) FROM wme_webhook_receipts"))
        .scalar()
        == 0
    )

    ok = AppendProviderDeployment.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        observation=observation,
        signature=signature,
    )
    assert ok.error is None, ok.error
    assert ok.replayed is False
    first_uuid = ok.provider_deployment.provider_uuid
    replay = AppendProviderDeployment.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token=run.fence_token,
        observation=observation,
        signature=signature,
    )
    assert replay.error is None
    assert replay.replayed is True
    assert replay.provider_deployment.provider_uuid == first_uuid
    assert (
        db_session.execute(text("SELECT COUNT(*) FROM wme_provider_deployments"))
        .scalar()
        == 1
    )
    receipts = db_session.execute(
        text(
            "SELECT verified, signature FROM wme_webhook_receipts"
        )
    ).fetchall()
    assert receipts == [(True, signature)]

    wrong_token = AppendProviderDeployment.mutate(
        None,
        _info(),
        deploy_run_uuid=run.deploy_run_uuid,
        fence_token="f" * 64,
        observation={"different": True},
        signature=signature,
    )
    assert err_code(wrong_token) == "FORBIDDEN"
    # The true cross-tenant case (RLS-invisible run under another
    # partition -> TENANT_SCOPE_INVALID) is certified on PostgreSQL in
    # test_postgres_certification.py.
