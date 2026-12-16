# -*- coding: utf-8 -*-
"""E-05 content governance + human review, unit level (SQLite behind
the repository boundary; RLS certification lives in
test_postgres_certification.py — plan §9).

Covers the frozen acceptance contract: revision-checked drafts
(STALE_SUBJECT), immutable idempotent versions with no mutation path,
repeatable shadow imports, agent principals rejected at the human
decision surface, approved_by rejected, stale subject hash and stale
CAS revisions rejected, and server-derived human actor recorded with
decision history readable via decisionRequestList."""
from __future__ import annotations

import pytest

from website_management_engine.handlers.config import Config
from website_management_engine.mutations.create_content_version import (
    CreateContentVersion,
)
from website_management_engine.mutations.import_shadow_content import (
    ImportShadowContent,
)
from website_management_engine.mutations.put_content_draft import (
    PutContentDraft,
)
from website_management_engine.mutations.record_content_decision import (
    RecordContentDecision,
)
from website_management_engine.mutations.request_content_review import (
    RequestContentReview,
)
from website_management_engine.models.repositories import get_repo
from website_management_engine.utils.actors import authorize
from website_management_engine.utils.errors import FORBIDDEN, EngineError

pytestmark = pytest.mark.unit

AGENT_MISLEADING_CONTEXT = {
    "partition_key": "ep1#part1",
    "endpoint_id": "ep1",
    "part_id": "part1",
    "user_id": "agent:runtime-1",
    "roles": ("operator",),  # a misleading human role carries no authority
}

APPROVER_CONTEXT = {
    "partition_key": "ep1#part1",
    "endpoint_id": "ep1",
    "part_id": "part1",
    "user_id": "ap#1",
    "roles": ("approver",),
}

EDITOR_CONTEXT = {
    "partition_key": "ep1#part1",
    "endpoint_id": "ep1",
    "part_id": "part1",
    "user_id": "ed#1",
    "roles": ("editor",),
}

AGENT_CONTEXT = {
    "partition_key": "ep1#part1",
    "endpoint_id": "ep1",
    "part_id": "part1",
    "user_id": "agent:runtime-1",
    "roles": ("agent",),
}

SHADOW_DOCUMENTS = [
    {
        "collection": {"name": "Pages", "slug": "pages"},
        "slug": "about",
        "title": "About",
        "locale": "en",
        "content": {"body": "shadow content"},
    }
]


def err_code(result):
    assert result.error is not None, "expected a structured error payload"
    return getattr(result.error.code, "name", str(result.error.code))


def seed_site(db_session):
    """One tenant + site (fixtures for content ownership FKs)."""
    db_session.execute(
        __import__("sqlalchemy").text(
            "INSERT INTO wme_tenants (partition_key, tenant_uuid, tenant_name, "
            "gateway_endpoint_id, gateway_part_id, status, hmac_secret_ref, "
            "revision, created_by, updated_by) "
            "VALUES ('ep1#part1', 't1', 'acme', 'ep1', 'part1', 'active', "
            "'ref', 0, 'op#1', 'op#1')"
        )
    )
    db_session.execute(
        __import__("sqlalchemy").text(
            "INSERT INTO wme_sites (partition_key, site_uuid, tenant_uuid, "
            "origin, allowed_locales, source_locale, authority_mode, "
            "active_config_version_uuid, revision, created_by, updated_by) "
            "VALUES ('ep1#part1', 'site1', 't1', 'https://a.example', "
            "'[\"en\"]', 'en', 'git-shadow', NULL, 0, 'op#1', 'op#1')"
        )
    )
    db_session.commit()


@pytest.mark.sqlite_only
def test_put_content_draft_requires_collection_and_records_provenance(
    db_session, operator_info
):
    seed_site(db_session)
    from website_management_engine.models.repositories import get_repo

    collection = get_repo("content_collection").insert(
        db_session,
        partition_key="ep1#part1",
        site_uuid="site1",
        name="Pages",
        slug="pages",
        source="manual",
        actor={"principal": "op#1"},
    )
    db_session.commit()
    created = PutContentDraft.mutate(
        None,
        operator_info,
        site_uuid="site1",
        collection_uuid=collection.collection_uuid,
        slug="about",
        title="About",
        content={"body": "hello"},
    )
    assert created.error is None, created.error
    assert created.content_document.slug == "about"
    document_uuid = created.content_document.document_uuid
    revised = PutContentDraft.mutate(
        None,
        operator_info,
        document_uuid=document_uuid,
        locale="en",
        content={"body": "hello v2"},
        expected_revision=created.content_document.revision,
    )
    assert revised.error is None
    assert revised.locale_content.content == {"body": "hello v2"}
    # Provenance: the draft change and document birth are audited.
    from sqlalchemy import text

    transitions = db_session.execute(
        text(
            "SELECT entity_type, trigger FROM wme_state_transitions "
            "ORDER BY created_at"
        )
    ).fetchall()
    assert any(t.trigger == "putContentDraft" for t in transitions)
    outbox = db_session.execute(
        text("SELECT operation FROM wme_outbox_events")
    ).fetchall()
    operations = {o.operation for o in outbox}
    assert "content_draft.created" in operations
    assert "content_draft.updated" in operations


def test_put_content_draft_stale_revision_rejected(db_session, operator_info):
    seed_site(db_session)
    from website_management_engine.models.repositories import get_repo
    from sqlalchemy import text

    collection = get_repo("content_collection").insert(
        db_session,
        partition_key="ep1#part1",
        site_uuid="site1",
        name="Pages",
        slug="pages",
        source="manual",
        actor={"principal": "op#1"},
    )
    db_session.commit()
    created = PutContentDraft.mutate(
        None, operator_info,
        site_uuid="site1", collection_uuid=collection.collection_uuid,
        slug="about", title="About", content={"body": "v1"},
    )
    assert created.error is None
    stale = PutContentDraft.mutate(
        None, operator_info,
        document_uuid=created.content_document.document_uuid,
        locale="en", content={"body": "v2"}, expected_revision=0,
    )
    assert err_code(stale) == "STALE_SUBJECT"
    # The stale write touched nothing.
    import json as _json
    locale_rows = db_session.execute(
        text("SELECT content FROM wme_locale_contents")
    ).fetchall()
    assert len(locale_rows) == 1
    stored = locale_rows[0][0]
    if isinstance(stored, str):
        stored = _json.loads(stored)
    assert stored == {"body": "v1"}


def test_put_content_draft_actor_policy_default_and_person_only(
    db_session, agent_info, operator_info, monkeypatch
):
    seed_site(db_session)
    from website_management_engine.models.repositories import get_repo

    collection = get_repo("content_collection").insert(
        db_session,
        partition_key="ep1#part1",
        site_uuid="site1",
        name="Pages",
        slug="pages",
        source="manual",
        actor={"principal": "op#1"},
    )
    db_session.commit()
    monkeypatch.delenv("WMS_CONTENT_DRAFT_ACTOR", raising=False)
    draft = dict(
        site_uuid="site1",
        collection_uuid=collection.collection_uuid,
        slug="agent-draft",
        title="Agent Draft",
        content={"body": "proposed by the agent"},
    )
    # Default (plan §6 E-05): the agent proposes; humans still decide.
    proposed = PutContentDraft.mutate(None, agent_info, **draft)
    assert proposed.error is None, proposed.error
    assert proposed.content_document.slug == "agent-draft"
    monkeypatch.setenv("WMS_CONTENT_DRAFT_ACTOR", "person-only")
    denied = PutContentDraft.mutate(
        None,
        agent_info,
        document_uuid=proposed.content_document.document_uuid,
        locale="en",
        content={"body": "agent revision"},
        expected_revision=proposed.content_document.revision,
    )
    assert err_code(denied) == "FORBIDDEN"
    # The person keeps authoring under the strict policy.
    revised = PutContentDraft.mutate(
        None,
        operator_info,
        document_uuid=proposed.content_document.document_uuid,
        locale="en",
        content={"body": "operator revision"},
        expected_revision=proposed.content_document.revision,
    )
    assert revised.error is None, revised.error
    assert revised.locale_content.content == {"body": "operator revision"}


def test_create_content_version_idempotent_and_immutable(
    db_session, operator_info
):
    seed_site(db_session)
    from website_management_engine.models.repositories import get_repo
    from sqlalchemy import text

    collection = get_repo("content_collection").insert(
        db_session, partition_key="ep1#part1", site_uuid="site1",
        name="Pages", slug="pages", source="manual",
        actor={"principal": "op#1"},
    )
    db_session.commit()
    created = PutContentDraft.mutate(
        None, operator_info,
        site_uuid="site1", collection_uuid=collection.collection_uuid,
        slug="about", title="About", content={"body": "snap"},
    )
    document_uuid = created.content_document.document_uuid
    first = CreateContentVersion.mutate(
        None, operator_info, document_uuid=document_uuid, locale="en",
        content={"body": "snap"}, source_hash="a" * 64,
    )
    assert first.error is None and first.replayed is False
    again = CreateContentVersion.mutate(
        None, operator_info, document_uuid=document_uuid, locale="en",
        content={"body": "snap"}, source_hash="a" * 64,
    )
    assert again.error is None and again.replayed is True
    assert again.content_version.version_uuid == (
        first.content_version.version_uuid
    )
    # No mutation path: the only write helper refuses version updates.
    with pytest.raises(ValueError):
        get_repo("content_version").insert_update(
            operator_info,
            partition_key="ep1#part1",
            version_uuid=first.content_version.version_uuid,
            content={"body": "tampered"},
        )


def test_import_shadow_content_repeatable(db_session, agent_info):
    seed_site(db_session)
    first = ImportShadowContent.mutate(
        None, agent_info,
        site_uuid="site1", source_type="git",
        source_ref="https://git.example/site",
        pinned_commit="c0ffee" + "0" * 58, source_hash="b" * 64,
        documents=SHADOW_DOCUMENTS,
    )
    assert first.error is None, first.error
    assert first.replayed is False
    batch = first.import_batch
    assert batch.pinned_commit == "c0ffee" + "0" * 58
    assert batch.source_hash == "b" * 64
    replay = ImportShadowContent.mutate(
        None, agent_info,
        site_uuid="site1", source_type="git",
        source_ref="https://git.example/site",
        pinned_commit="c0ffee" + "0" * 58, source_hash="b" * 64,
        documents=SHADOW_DOCUMENTS,
    )
    assert replay.error is None and replay.replayed is True
    assert replay.import_batch.batch_uuid == batch.batch_uuid
    from sqlalchemy import text

    counts = db_session.execute(
        text(
            "SELECT (SELECT COUNT(*) FROM wme_import_batches), "
            "(SELECT COUNT(*) FROM wme_content_collections), "
            "(SELECT COUNT(*) FROM wme_content_documents), "
            "(SELECT COUNT(*) FROM wme_content_versions)"
        )
    ).fetchall()
    assert tuple(counts[0]) == (1, 1, 1, 1)
    created = db_session.execute(
        text("SELECT source FROM wme_content_documents")
    ).fetchall()
    assert created[0][0] == "shadow_import"


def test_agent_principal_rejected_at_human_decision(db_session):
    # Even carrying a human role, an agent principal cannot decide.
    result = RecordContentDecision.mutate(
        None,
        __import__("types").SimpleNamespace(context=AGENT_MISLEADING_CONTEXT),
        request_uuid="whatever",
        action="approve",
        subject_hash="0" * 64,
    )
    assert err_code(result) == "FORBIDDEN"
    # No request row was read at all: the guard fires first.
    from sqlalchemy import text

    assert (
        db_session.execute(text("SELECT COUNT(*) FROM wme_approval_decisions"))
        .scalar()
        == 0
    )


def test_approved_by_argument_rejected(db_session):
    result = RecordContentDecision.mutate(
        None, __import__("types").SimpleNamespace(context=APPROVER_CONTEXT),
        request_uuid="whatever", action="approve", subject_hash="0" * 64,
        approved_by="someone-else",
    )
    assert err_code(result) == "FORBIDDEN"


def test_decision_flow_stale_subject_and_success(db_session):
    seed_site(db_session)
    info = __import__("types").SimpleNamespace(context=EDITOR_CONTEXT)
    from website_management_engine.models.repositories import get_repo
    from sqlalchemy import text

    collection = get_repo("content_collection").insert(
        db_session, partition_key="ep1#part1", site_uuid="site1",
        name="Pages", slug="pages", source="manual",
        actor={"principal": "ed#1"},
    )
    db_session.commit()
    draft = PutContentDraft.mutate(
        None, info,
        site_uuid="site1", collection_uuid=collection.collection_uuid,
        slug="about", title="About", content={"body": "draft"},
    )
    document_uuid = draft.content_document.document_uuid
    version = CreateContentVersion.mutate(
        None, info, document_uuid=document_uuid, locale="en",
    )
    assert version.error is None
    subject_hash = version.content_version.content_hash

    request = RequestContentReview.mutate(
        None, info, subject_type="content_version",
        subject_uuid=version.content_version.version_uuid,
    )
    assert request.error is None
    request_uuid = request.decision_request.request_uuid
    dup = RequestContentReview.mutate(
        None, info, subject_type="content_version",
        subject_uuid=version.content_version.version_uuid,
    )
    assert dup.decision_request.request_uuid == request_uuid

    decider = __import__("types").SimpleNamespace(context=APPROVER_CONTEXT)
    # Wrong subject hash -> STALE_SUBJECT before any row is written.
    stale_hash = RecordContentDecision.mutate(
        None, decider, request_uuid=request_uuid, action="approve",
        subject_hash="f" * 64, destination="workbench",
    )
    assert err_code(stale_hash) == "STALE_SUBJECT"
    decided = RecordContentDecision.mutate(
        None, decider, request_uuid=request_uuid, action="approve",
        subject_hash=subject_hash, destination="workbench",
    )
    assert decided.error is None, decided.error
    assert decided.decision.decided_by == "ap#1"
    assert decided.decision.actor_kind == "person"
    assert decided.decision.subject_hash == subject_hash
    # One decision per request; a second decision conflicts.
    again = RecordContentDecision.mutate(
        None, decider, request_uuid=request_uuid, action="reject",
        subject_hash=subject_hash,
    )
    assert err_code(again) == "CONFLICT"
    # Decision history readable.
    actor = {
        "principal": APPROVER_CONTEXT["user_id"],
        "kind": "person",
        "partition_key": "ep1#part1",
        "roles": ["approver"],
    }
    repository = get_repo("decision_request")
    listed = repository.list(
        __import__("types").SimpleNamespace(context={"partition_key": "ep1#part1"}),
        status="pending",
    )
    assert listed.decision_request_list == []
    decided_list = repository.list(
        __import__("types").SimpleNamespace(context={"partition_key": "ep1#part1"}),
        status="decided",
    )
    assert len(decided_list.decision_request_list) == 1
    assert (
        decided_list.decision_request_list[0].resolved_decision_uuid
        == decided.decision.decision_uuid
    )
    actions = db_session.execute(
        text("SELECT actor_principal, actor_kind FROM wme_human_actions")
    ).fetchall()
    assert actions == [("ap#1", "person")]


def test_stale_cas_on_decision_rejected(db_session):
    seed_site(db_session)
    info = __import__("types").SimpleNamespace(context=EDITOR_CONTEXT)
    from website_management_engine.models.repositories import get_repo

    collection = get_repo("content_collection").insert(
        db_session, partition_key="ep1#part1", site_uuid="site1",
        name="Pages", slug="pages", source="manual",
        actor={"principal": "ed#1"},
    )
    db_session.commit()
    draft = PutContentDraft.mutate(
        None, info,
        site_uuid="site1", collection_uuid=collection.collection_uuid,
        slug="about", title="About", content={"body": "draft"},
    )
    version = CreateContentVersion.mutate(
        None, info, document_uuid=draft.content_document.document_uuid,
        locale="en",
    )
    request = RequestContentReview.mutate(
        None, info, subject_uuid=version.content_version.version_uuid
    )
    decider = __import__("types").SimpleNamespace(context=APPROVER_CONTEXT)
    stale = RecordContentDecision.mutate(
        None, decider,
        request_uuid=request.decision_request.request_uuid,
        action="approve", subject_hash=subject_hash_of(request),
        expected_revision=-1,
    )
    assert err_code(stale) == "STALE_SUBJECT"


def subject_hash_of(request):
    return request.decision_request.subject_hash
