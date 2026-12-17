#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Seed one registered tenant partition with a realistic demo dataset.

The rows exercise every engine read surface the workbench renders:
sites and assistant config versions, the marketing connection and its
lead handoff, content documents with version lineage and a pending
review, a frozen release manifest, the translation policy and an
artifact, analytics, GEO/insight/proposal evidence, and a social draft
through its frozen version and parked publication.

The seed writes through SQLAlchemy Core INSERTs inside the tenant's
RLS scope, never through the GraphQL mutations (those need an
authenticated principal; this is a one-off run with the engine-migrate
credential). Every statement runs in one transaction, so a failure
mid-way leaves the partition exactly as it was. Rows carry fixed
identifiers and content hashes, and each INSERT uses ``ON CONFLICT DO
NOTHING`` on the table's natural key, so re-running the seed is a no-op.

Run from the repository root (or anywhere; the script locates the
engine package itself):

    python website_management_engine/scripts/seed_demo.py
    python website_management_engine/scripts/seed_demo.py --partition <key>

``--partition`` accepts the engine partition key (``endpoint#part-id``)
or the bare gateway part id of a registered tenant. The database URL
comes from ``DATABASE_URL`` (the variable the engine-migrate container
uses) and otherwise from ``POSTGRES_USER`` / ``POSTGRES_PASSWORD`` /
``POSTGRES_HOST_PORT`` in ``docker-website-management-gateway/.env``.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple
from urllib.parse import quote_plus

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402

from website_management_engine.handlers.config import Config  # noqa: E402
from website_management_engine.models.postgresql import (  # noqa: E402
    AnalyticsConnectionModel,
    ArtifactModel,
    AssistantConfigVersionModel,
    AssistantSessionModel,
    ContentCollectionModel,
    ContentDocumentModel,
    ContentInsightModel,
    ContentVersionModel,
    DecisionRequestModel,
    DeploymentTargetModel,
    EnhancementProposalModel,
    GEOObservationModel,
    InsightEvidenceModel,
    LeadHandoffModel,
    LocaleContentModel,
    MarketingConnectionModel,
    MetricsSnapshotModel,
    ReleaseItemModel,
    ReleaseManifestModel,
    SiteModel,
    SocialAccountConnectionModel,
    SocialPostDraftModel,
    SocialPostVersionModel,
    SocialPublicationModel,
    TenantModel,
    TranslationPolicyVersionModel,
)
from website_management_engine.models.repositories.artifact_repo import (  # noqa: E402
    ArtifactPGRepository,
)
from website_management_engine.models.repositories.geo_observation_repo import (  # noqa: E402
    observation_hash_for,
)
from website_management_engine.models.repositories.metrics_snapshot_repo import (  # noqa: E402
    snapshot_hash_for,
)
from website_management_engine.models.repositories.release_manifest_repo import (  # noqa: E402
    manifest_hash_for,
)
from website_management_engine.models.repositories.social_post_version_repo import (  # noqa: E402
    social_post_hash,
)
from website_management_engine.utils.crypto import content_hash, hmac_payload  # noqa: E402
from website_management_engine.utils.rls import set_rls_context  # noqa: E402

REPO_ROOT = ENGINE_ROOT.parent
GATEWAY_ENV = REPO_ROOT / "docker-website-management-gateway" / ".env"

# The gateway part id of the tenant the Phase 2 workbench run registered
# ("Phase 2 WB mxrrucc0"); the engine partition key is
# ``wme-local#<part id>``.
DEFAULT_PARTITION = "da6f19e2-d4fe-4de3-9d9d-27fa013efd87"
DEFAULT_DATABASE = "wme"

DEMO_ORIGIN = "https://demo.example.test"
SEED_ACTOR = "seed:demo-operator"
# Fixed instant for every hash-bearing timestamp (observation and metric
# windows, lease) so a re-run computes the same hashes and replays.
SEED_AT = dt.datetime(2026, 12, 17, 9, 0, tzinfo=dt.timezone.utc)
CONSENT_POLICY_VERSION = "consent-2026.1"

# Fixed identifiers: readable handles that make the seeded rows easy to
# spot and stable across re-runs (every table's primary key is scoped by
# partition_key, so the same handles can seed several partitions).
IDS = {
    "site": "site_001",
    "config_active": "cfgv_0001",
    "config_draft": "cfgv_0002",
    "session": "sess_0001",
    "connection": "mconn_0001",
    "handoff": "handoff_0001",
    "collection": "coll_pages",
    "doc_home": "doc_home",
    "doc_pricing": "doc_pricing",
    "doc_about": "doc_about",
    "request": "dreq_0001",
    "target": "target_0001",
    "manifest": "manifest_0001",
    "policy": "policy_v1",
    "artifact": "artifact_0001",
    "analytics": "anaconn_0001",
    "snapshot": "snap_0001",
    "insight": "insight_0001",
    "proposal": "proposal_0001",
    "social_account": "socacct_0001",
    "social_draft": "sdraft_0001",
    "social_version": "sver_0001",
    "social_publication": "spub_0001",
}

Row = Dict[str, Any]
Rows = Dict[str, List[Row]]


# --------------------------------------------------------------------------
# Pure row construction (no database): the single source of the dataset
# --------------------------------------------------------------------------


def _page(title: str, intro: str, bullets: Sequence[str]) -> Row:
    return {"title": title, "intro": intro, "bullets": list(bullets)}


HOME_V1 = _page(
    "Continuum — ship your website as a product",
    "Continuum turns a Git-authoritative website into a governed product: "
    "drafts stay human-reviewed and releases stay bound to exact content.",
    [
        "Human-only review decisions bound to the exact content hash",
        "Frozen release manifests with exact-version items",
        "Assistant sessions scoped to the approved configuration",
    ],
)
HOME_V2 = _page(
    "Continuum — ship your website as a product, in every locale",
    "Continuum turns a Git-authoritative website into a governed, "
    "localized product: drafts stay human-reviewed and releases stay "
    "bound to exact content.",
    [
        "Human-only review decisions bound to the exact content hash",
        "Frozen release manifests with exact-version items",
        "Translation policy with required and optional locales",
        "Assistant sessions scoped to the approved configuration",
    ],
)
PRICING_V1 = _page(
    "Pricing",
    "One plan per site. Every plan includes the review gate, the release "
    "seam and the assistant configuration surface.",
    [
        "Starter — one site, one assistant configuration",
        "Team — up to ten sites with shared translation policy",
        "Enterprise — dedicated partition and SSO",
    ],
)
ABOUT_V1 = _page(
    "About Continuum",
    "Continuum is built by a small platform team that believes website "
    "changes should read like product changes: proposed, reviewed and "
    "released with evidence.",
    ["Founded in 2025", "Remote-first across four time zones"],
)


def _version(
    partition_key: str,
    site_uuid: str,
    version_uuid: str,
    document_uuid: str,
    locale_content_uuid: str,
    version_no: int,
    content: Row,
) -> Row:
    return {
        "partition_key": partition_key,
        "version_uuid": version_uuid,
        "site_uuid": site_uuid,
        "document_uuid": document_uuid,
        "locale_content_uuid": locale_content_uuid,
        "locale": "en-US",
        "version_no": version_no,
        "content_hash": content_hash(content),
        "content": content,
        "source_type": "manual",
        "source_ref": None,
        "source_hash": None,
        "created_by": SEED_ACTOR,
        "updated_by": SEED_ACTOR,
    }


def _document(
    partition_key: str,
    site_uuid: str,
    document_uuid: str,
    slug: str,
    title: str,
    document_type: str,
) -> Row:
    return {
        "partition_key": partition_key,
        "document_uuid": document_uuid,
        "site_uuid": site_uuid,
        "collection_uuid": IDS["collection"],
        "slug": slug,
        "title": title,
        "document_type": document_type,
        "source": "manual",
        "created_by": SEED_ACTOR,
        "updated_by": SEED_ACTOR,
    }


def _locale_content(
    partition_key: str,
    site_uuid: str,
    document_uuid: str,
    locale_content_uuid: str,
    content: Row,
) -> Row:
    return {
        "partition_key": partition_key,
        "locale_content_uuid": locale_content_uuid,
        "site_uuid": site_uuid,
        "document_uuid": document_uuid,
        "locale": "en-US",
        "status": "draft",
        "content": content,
        "source": "manual",
        "created_by": SEED_ACTOR,
        "updated_by": SEED_ACTOR,
    }


def build_demo_rows(partition_key: str, tenant_uuid: str) -> Rows:
    """Every row of the demo dataset for one tenant, keyed by table.

    ``tenant_uuid`` is the registered tenant's uuid; every site-scoped
    row references the single demo site. No database is touched.
    """
    site = IDS["site"]
    rows: Rows = {}

    rows["sites"] = [
        {
            "partition_key": partition_key,
            "site_uuid": site,
            "tenant_uuid": tenant_uuid,
            "origin": DEMO_ORIGIN,
            "allowed_locales": ["en-US", "fr-FR"],
            "source_locale": "en-US",
            # The only authority mode the engine supports (create_site
            # refuses any other value).
            "authority_mode": "git-shadow",
            "active_config_version_uuid": IDS["config_active"],
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    disclosure = {
        "en-US": {
            "text": "Answers come from an AI assistant and may be inaccurate.",
            "version": "d1",
        },
        "fr-FR": {
            "text": "Les réponses proviennent d'un assistant IA et peuvent contenir des erreurs.",
            "version": "d1",
        },
    }
    rows["assistant_config_versions"] = [
        {
            "partition_key": partition_key,
            "config_version_uuid": IDS["config_active"],
            "site_uuid": site,
            "version_no": 1,
            "status": "active",
            "knowledge_scope": {"collections": ["pages"], "max_documents": 50},
            "allowed_lead_fields": ["name", "company", "intent"],
            "allowed_tools": ["site_search", "page_preview"],
            "disclosure": disclosure,
            "consent_policy_version": CONSENT_POLICY_VERSION,
            "model_provider": "openai",
            "model_name": "gpt-6.2",
            "model_terms_version": "openai-2026-06",
            "session_expiry_policy": {"session_ttl_seconds": 3600},
            "approved_at": SEED_AT,
            "approved_by": SEED_ACTOR,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        },
        {
            "partition_key": partition_key,
            "config_version_uuid": IDS["config_draft"],
            "site_uuid": site,
            "version_no": 2,
            "status": "draft",
            "knowledge_scope": {"collections": ["pages"], "max_documents": 200},
            "allowed_lead_fields": ["name", "company", "intent", "team_size"],
            "allowed_tools": ["site_search", "page_preview", "release_status"],
            "disclosure": disclosure,
            "consent_policy_version": CONSENT_POLICY_VERSION,
            "model_provider": "openai",
            "model_name": "gpt-6.2-mini",
            "model_terms_version": "openai-2026-06",
            "session_expiry_policy": {"session_ttl_seconds": 1800},
            "approved_at": None,
            "approved_by": None,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        },
    ]

    rows["assistant_sessions"] = [
        {
            "partition_key": partition_key,
            "session_uuid": IDS["session"],
            "site_uuid": site,
            "config_version_uuid": IDS["config_active"],
            # Only the token hash is ever stored (S2-2).
            "token_hash": hashlib.sha256(b"demo-visitor-token").hexdigest(),
            "owner_principal": "visitor:demo",
            "status": "active",
            "expires_at": SEED_AT + dt.timedelta(hours=1),
            "expired_at": None,
            "bounded_task_refs": {"task": "pricing-question", "document": IDS["doc_pricing"]},
            "created_by": "visitor:demo",
            "updated_by": "visitor:demo",
        }
    ]

    rows["marketing_connections"] = [
        {
            "partition_key": partition_key,
            "connection_uuid": IDS["connection"],
            "site_uuid": site,
            "mapped_endpoint": "https://marketing.example.test/intake/web-form",
            "mapped_partition": "mkt-demo-partition",
            "contract_version": "1.0.0",
            "allowed_operations": ["local_only_intake"],
            # Recorded evidence is the only thing that certifies intake
            # (siteReadiness): all four register capabilities at 1.0.0.
            "readiness_evidence": {
                name: {
                    "certified": True,
                    "contract_version": "1.0.0",
                    "certified_by": SEED_ACTOR,
                    "certified_at": SEED_AT.isoformat(),
                }
                for name in (
                    "lead_intake_local_only",
                    "lead_intake_idempotency",
                    "lead_retention_restricted",
                    "service_permissions_verified",
                )
            },
            "status": "active",
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    submission_key = "web-form-2026-12-17-0001"
    rows["lead_handoffs"] = [
        {
            "partition_key": partition_key,
            "handoff_uuid": IDS["handoff"],
            "session_uuid": IDS["session"],
            "site_uuid": site,
            "marketing_connection_uuid": IDS["connection"],
            "submission_key": submission_key,
            # Fingerprint of the (discarded) confirmed payload; the engine
            # stores the HMAC only (E-PII-01).
            "confirmed_payload_hmac": hmac_payload(
                b"seed-demo-hmac-key", {"submission_key": submission_key}
            ),
            "consent_policy_version": CONSENT_POLICY_VERSION,
            "remote_receipt_reference": "mkt:lead:8f3a2c1d",
            # The engine's "submitted with a remote receipt" state.
            "recovery_state": "Received",
            "created_by": "visitor:demo",
            "updated_by": "visitor:demo",
        }
    ]

    rows["content_collections"] = [
        {
            "partition_key": partition_key,
            "collection_uuid": IDS["collection"],
            "site_uuid": site,
            "name": "Pages",
            "slug": "pages",
            "source": "manual",
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    documents = (
        (IDS["doc_home"], "home", "Home", "page"),
        (IDS["doc_pricing"], "pricing", "Pricing", "page"),
        (IDS["doc_about"], "about", "About", "page"),
    )
    rows["content_documents"] = [
        _document(partition_key, site, uuid, slug, title, kind)
        for uuid, slug, title, kind in documents
    ]
    rows["locale_contents"] = [
        _locale_content(partition_key, site, IDS["doc_home"], "lc_home_en", HOME_V2),
        _locale_content(partition_key, site, IDS["doc_pricing"], "lc_pricing_en", PRICING_V1),
        _locale_content(partition_key, site, IDS["doc_about"], "lc_about_en", ABOUT_V1),
    ]
    # home: v1 is the released snapshot (bound by the manifest), v2 is
    # the edited draft awaiting review; pricing: released; about: draft.
    rows["content_versions"] = [
        _version(partition_key, site, "ver_home_1", IDS["doc_home"], "lc_home_en", 1, HOME_V1),
        _version(partition_key, site, "ver_home_2", IDS["doc_home"], "lc_home_en", 2, HOME_V2),
        _version(partition_key, site, "ver_pricing_1", IDS["doc_pricing"], "lc_pricing_en", 1, PRICING_V1),
        _version(partition_key, site, "ver_about_1", IDS["doc_about"], "lc_about_en", 1, ABOUT_V1),
    ]

    rows["decision_requests"] = [
        {
            "partition_key": partition_key,
            "request_uuid": IDS["request"],
            "site_uuid": site,
            "subject_type": "content_version",
            "subject_uuid": "ver_home_2",
            "subject_hash": content_hash(HOME_V2),
            "request_type": "content_review",
            "requested_by": SEED_ACTOR,
            "status": "pending",
            "resolved_decision_uuid": None,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    rows["deployment_targets"] = [
        {
            "partition_key": partition_key,
            "target_uuid": IDS["target"],
            "site_uuid": site,
            "provider": "vercel",
            "account_ref": "team:continuum-demo",
            "status": "authorized",
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    manifest_title = "2026.12 launch — home and pricing"
    manifest_items = [
        ("ver_home_1", HOME_V1, "v1"),
        ("ver_pricing_1", PRICING_V1, "v1"),
    ]
    item_payload = [
        {"subject_uuid": uuid, "subject_hash": content_hash(content), "exact_version": exact}
        for uuid, content, exact in manifest_items
    ]
    rows["release_manifests"] = [
        {
            "partition_key": partition_key,
            "manifest_uuid": IDS["manifest"],
            "site_uuid": site,
            "target_uuid": IDS["target"],
            "title": manifest_title,
            "status": "frozen",
            "manifest_hash": manifest_hash_for(site, IDS["target"], manifest_title, item_payload),
            "item_count": len(item_payload),
            "frozen_by": SEED_ACTOR,
            "frozen_at": SEED_AT,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]
    rows["release_items"] = [
        {
            "partition_key": partition_key,
            "item_uuid": f"ritem_{index + 1:04d}",
            "manifest_uuid": IDS["manifest"],
            "item_index": index,
            "item_type": "content_version",
            "subject_uuid": item["subject_uuid"],
            "subject_hash": item["subject_hash"],
            "exact_version": item["exact_version"],
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
        for index, item in enumerate(item_payload)
    ]

    rows["translation_policy_versions"] = [
        {
            "partition_key": partition_key,
            "policy_uuid": IDS["policy"],
            "site_uuid": site,
            "version": 1,
            "required_locales": ["en-US"],
            "optional_locales": ["fr-FR"],
            "stale_after_hours": 72,
            "status": "current",
            "superseded_by_uuid": None,
            "has_required_locales": True,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    hreflang = (
        '<link rel="alternate" hreflang="en-US" href="https://demo.example.test/" />\n'
        '<link rel="alternate" hreflang="fr-FR" href="https://demo.example.test/fr/" />\n'
        '<link rel="alternate" hreflang="x-default" href="https://demo.example.test/" />\n'
    )
    hreflang_hash = content_hash(hreflang)
    rows["artifacts"] = [
        {
            "partition_key": partition_key,
            "artifact_uuid": IDS["artifact"],
            "site_uuid": site,
            "kind": "hreflang",
            "locale": "fr-FR",
            "generated_from_policy_uuid": IDS["policy"],
            "generated_from_content_version_uuids": ["ver_home_1"],
            "content": hreflang,
            "content_hash": hreflang_hash,
            "dedupe_key": ArtifactPGRepository.dedupe_key_for("hreflang", "fr-FR", hreflang_hash),
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    rows["analytics_connections"] = [
        {
            "partition_key": partition_key,
            "connection_uuid": IDS["analytics"],
            "site_uuid": site,
            "source": "ga4",
            "property_ref": "properties/492138570",
            "credential_ref": "vault:wme/demo/analytics/ga4",
            "mapping_notes": {"property": "Continuum demo"},
            "duplicate_window_hours": 24,
            "status": "active",
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    window_start = SEED_AT - dt.timedelta(days=7)
    snapshot_data = {
        "sessions": 1842,
        "page_views": 5317,
        "conversion_rate": 0.021,
        "top_pages": [
            {"path": "/", "sessions": 1204},
            {"path": "/pricing", "sessions": 611},
        ],
    }
    rows["metrics_snapshots"] = [
        {
            "partition_key": partition_key,
            "snapshot_uuid": IDS["snapshot"],
            "site_uuid": site,
            "analytics_connection_uuid": IDS["analytics"],
            "source": "ga4",
            "window_start": window_start,
            "window_end": SEED_AT,
            "timezone": "UTC",
            "data": snapshot_data,
            "complete": True,
            "missing_sources": [],
            "snapshot_hash": snapshot_hash_for(
                connection_uuid=IDS["analytics"],
                source="ga4",
                window_start=window_start,
                window_end=SEED_AT,
                timezone="UTC",
                data=snapshot_data,
                complete=True,
                missing_sources=[],
            ),
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    observations = (
        ("geo_0001", "continuum website platform alternatives", "en-US", "cited",
         ["https://demo.example.test/", "https://demo.example.test/pricing"],
         {"engine": "chatgpt", "answer_position": 3}),
        ("geo_0002", "how to ship a website release with git", "fr-FR", "not-observed",
         [], {"engine": "perplexity"}),
    )
    rows["geo_observations"] = []
    for index, (uuid, cohort, locale, status, refs, notes) in enumerate(observations):
        observed_at = SEED_AT - dt.timedelta(days=index + 1)
        rows["geo_observations"].append(
            {
                "partition_key": partition_key,
                "observation_uuid": uuid,
                "site_uuid": site,
                "query_cohort": cohort,
                "locale": locale,
                "surface": "web",
                "status": status,
                "observed_at": observed_at,
                "citation_refs": refs,
                "evidence_notes": notes,
                "observation_hash": observation_hash_for(
                    site_uuid=site,
                    query_cohort=cohort,
                    locale=locale,
                    surface="web",
                    status=status,
                    observed_at=observed_at,
                ),
                "created_by": SEED_ACTOR,
                "updated_by": SEED_ACTOR,
            }
        )

    rows["content_insights"] = [
        {
            "partition_key": partition_key,
            "insight_uuid": IDS["insight"],
            "site_uuid": site,
            "hypothesis": (
                "The pricing comparison table is the passage cited for "
                "'continuum pricing' queries; a localized fr-FR table "
                "would lift citations on the fr-FR cohort."
            ),
            "baseline_window_start": window_start,
            "baseline_window_end": SEED_AT,
            "comparison_window_start": SEED_AT + dt.timedelta(days=1),
            "comparison_window_end": SEED_AT + dt.timedelta(days=8),
            "baseline_content_version_uuid": "ver_pricing_1",
            "confounder_notes": [
                {"label": "paid", "note": "Search ads ran during the comparison window"}
            ],
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]
    rows["insight_evidence"] = [
        {
            "partition_key": partition_key,
            "insight_uuid": IDS["insight"],
            "evidence_type": evidence_type,
            "evidence_uuid": evidence_uuid,
        }
        for evidence_type, evidence_uuid in (
            ("metrics_snapshot", IDS["snapshot"]),
            ("geo_observation", "geo_0001"),
        )
    ]
    rows["enhancement_proposals"] = [
        {
            "partition_key": partition_key,
            "proposal_uuid": IDS["proposal"],
            "site_uuid": site,
            "insight_uuid": IDS["insight"],
            "baseline_content_version_uuid": "ver_pricing_1",
            "target_content_version_uuid": None,
            "proposed_text": (
                "Add a fr-FR comparison table under the pricing bullets, "
                "mirroring the en-US Starter / Team / Enterprise rows."
            ),
            "limitations": ["Observation window is seven days", "No fr-FR surface sampled"],
            "status": "proposed",
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]

    social_body = (
        "Release 2026.12 is frozen: home and pricing ship with a "
        "localized fr-FR hreflang table. The review gate stayed "
        "human-only end to end."
    )
    media_refs = ["media://demo/release-2026-12.png"]
    link_metadata = {"url": "https://demo.example.test/changelog/2026-12", "title": "Release 2026.12"}
    rows["social_account_connections"] = [
        {
            "partition_key": partition_key,
            "connection_uuid": IDS["social_account"],
            "site_uuid": site,
            "tenant_uuid": tenant_uuid,
            "platform": "linkedin",
            "account_handle": "@continuumdemo",
            "credential_ref": "vault:wme/demo/social/linkedin",
            "mapping_notes": {"page": "Continuum"},
            "status": "linked",
            "linked_by": SEED_ACTOR,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]
    rows["social_post_drafts"] = [
        {
            "partition_key": partition_key,
            "draft_uuid": IDS["social_draft"],
            "site_uuid": site,
            "tenant_uuid": tenant_uuid,
            "platform": "linkedin",
            "body": social_body,
            "media_refs": media_refs,
            "link_metadata": link_metadata,
            "status": "draft",
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]
    rows["social_post_versions"] = [
        {
            "partition_key": partition_key,
            "version_uuid": IDS["social_version"],
            "draft_uuid": IDS["social_draft"],
            "site_uuid": site,
            "tenant_uuid": tenant_uuid,
            "platform": "linkedin",
            "body": social_body,
            "media_refs": media_refs,
            "link_metadata": link_metadata,
            "post_hash": social_post_hash("linkedin", social_body, media_refs, link_metadata),
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]
    rows["social_publications"] = [
        {
            "partition_key": partition_key,
            "publication_uuid": IDS["social_publication"],
            "version_uuid": IDS["social_version"],
            "draft_uuid": IDS["social_draft"],
            "site_uuid": site,
            "destination": "linkedin:company:continuum-demo",
            "platform": "linkedin",
            "post_hash": social_post_hash("linkedin", social_body, media_refs, link_metadata),
            # An unknown provider outcome parks the claim for human
            # reconciliation (E-OPS-01); it is never an auto-failure.
            "status": "pending_reconciliation",
            "outcome": None,
            "provider_refs": [],
            "observation_evidence": {"http_status": 202, "provider_message": "post id pending"},
            "reconciliation": None,
            "fence_token_hash": hashlib.sha256(b"seed-demo-fence-token").hexdigest(),
            "lease_seconds": 600,
            "lease_expires_at": SEED_AT + dt.timedelta(seconds=600),
            "started_by": SEED_ACTOR,
            "completed_at": None,
            "created_by": SEED_ACTOR,
            "updated_by": SEED_ACTOR,
        }
    ]
    return rows


# --------------------------------------------------------------------------
# Database write
# --------------------------------------------------------------------------

# Models in foreign-key order: every row's parents precede it.
MODELS = {
    "sites": SiteModel,
    "assistant_config_versions": AssistantConfigVersionModel,
    "assistant_sessions": AssistantSessionModel,
    "marketing_connections": MarketingConnectionModel,
    "lead_handoffs": LeadHandoffModel,
    "content_collections": ContentCollectionModel,
    "content_documents": ContentDocumentModel,
    "locale_contents": LocaleContentModel,
    "content_versions": ContentVersionModel,
    "decision_requests": DecisionRequestModel,
    "deployment_targets": DeploymentTargetModel,
    "release_manifests": ReleaseManifestModel,
    "release_items": ReleaseItemModel,
    "translation_policy_versions": TranslationPolicyVersionModel,
    "artifacts": ArtifactModel,
    "analytics_connections": AnalyticsConnectionModel,
    "metrics_snapshots": MetricsSnapshotModel,
    "geo_observations": GEOObservationModel,
    "content_insights": ContentInsightModel,
    "insight_evidence": InsightEvidenceModel,
    "enhancement_proposals": EnhancementProposalModel,
    "social_account_connections": SocialAccountConnectionModel,
    "social_post_drafts": SocialPostDraftModel,
    "social_post_versions": SocialPostVersionModel,
    "social_publications": SocialPublicationModel,
}

# Natural unique keys that differ from the primary key: the same
# constraints the engine's mutations dedupe on. Tables not listed here
# conflict on their primary key.
NATURAL_KEYS = {
    "sites": ("partition_key", "origin"),
    "assistant_config_versions": ("partition_key", "site_uuid", "version_no"),
    "marketing_connections": ("partition_key", "site_uuid", "mapped_partition"),
    "lead_handoffs": ("partition_key", "marketing_connection_uuid", "submission_key"),
    "content_collections": ("partition_key", "site_uuid", "slug"),
    "content_documents": ("partition_key", "collection_uuid", "slug"),
    "locale_contents": ("partition_key", "document_uuid", "locale"),
    "content_versions": ("partition_key", "locale_content_uuid", "content_hash"),
    "release_manifests": ("partition_key", "manifest_hash"),
    "release_items": ("partition_key", "manifest_uuid", "item_type", "subject_uuid"),
    "translation_policy_versions": ("partition_key", "site_uuid", "version"),
    "artifacts": ("partition_key", "site_uuid", "dedupe_key"),
    "analytics_connections": ("partition_key", "site_uuid", "source", "property_ref"),
    "metrics_snapshots": ("partition_key", "snapshot_hash"),
    "geo_observations": ("partition_key", "observation_hash"),
    "social_account_connections": ("partition_key", "site_uuid", "platform", "account_handle"),
    "social_post_versions": ("partition_key", "draft_uuid", "post_hash"),
    "social_publications": ("partition_key", "version_uuid", "destination"),
}


def conflict_key(table: str) -> List[str]:
    model = MODELS[table]
    if table in NATURAL_KEYS:
        return list(NATURAL_KEYS[table])
    return [column.name for column in model.__table__.primary_key.columns]


def insert_rows(session: Any, table: str, rows: Sequence[Row]) -> int:
    """INSERT every row with ON CONFLICT DO NOTHING; return rows written."""
    written = 0
    for row in rows:
        result = session.execute(
            insert(MODELS[table])
            .values(**row)
            .on_conflict_do_nothing(index_elements=conflict_key(table))
        )
        written += int(result.rowcount or 0)
    return written


def resolve_tenant(session: Any, requested: str) -> Tuple[str, str]:
    """(partition_key, tenant_uuid) of the registered tenant named by
    ``requested``: a full partition key (``endpoint#part-id``) or a bare
    gateway part id. A bare id is looked up across tenants, which only
    the migration credential can do (the runtime role reads under RLS).
    """
    if "#" in requested:
        set_rls_context(session, requested)
        rows = session.execute(
            select(TenantModel.partition_key, TenantModel.tenant_uuid).where(
                TenantModel.partition_key == requested
            )
        ).all()
    else:
        rows = session.execute(
            select(TenantModel.partition_key, TenantModel.tenant_uuid).where(
                TenantModel.gateway_part_id == requested
            )
        ).all()
    if not rows:
        raise SystemExit(
            f"no registered tenant for partition {requested!r}; register the "
            "tenant (createTenant) before seeding it"
        )
    if len(rows) > 1:
        keys = ", ".join(sorted(str(row[0]) for row in rows))
        raise SystemExit(
            f"part id {requested!r} is registered under several tenants ({keys}); "
            "pass the full partition key"
        )
    partition_key, tenant_uuid = str(rows[0][0]), str(rows[0][1])
    set_rls_context(session, partition_key)
    return partition_key, tenant_uuid


def partition_counts(session: Any, partition_key: str) -> Dict[str, int]:
    return {
        table: int(
            session.execute(
                select(func.count())
                .select_from(model)
                .where(model.partition_key == partition_key)
            ).scalar_one()
        )
        for table, model in MODELS.items()
    }


def database_url() -> str:
    """The engine-migrate credential: ``DATABASE_URL`` or the gateway
    compose file's POSTGRES_* settings, aimed at the published port."""
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if url:
        return url
    settings: Dict[str, str] = {}
    if GATEWAY_ENV.is_file():
        for line in GATEWAY_ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            settings[key.strip()] = value.strip().strip("'\"")
    user = settings.get("POSTGRES_USER") or "wme"
    password = settings.get("POSTGRES_PASSWORD") or ""
    if not password:
        raise SystemExit(
            f"DATABASE_URL is unset and {GATEWAY_ENV} carries no POSTGRES_PASSWORD"
        )
    port = settings.get("POSTGRES_HOST_PORT") or "5432"
    database = settings.get("POSTGRES_DB") or DEFAULT_DATABASE
    return (
        f"postgresql+psycopg2://{user}:{quote_plus(password)}"
        f"@127.0.0.1:{port}/{database}"
    )


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed one registered tenant partition with the demo dataset."
    )
    parser.add_argument(
        "--partition",
        default=DEFAULT_PARTITION,
        help="engine partition key (endpoint#part-id) or gateway part id "
        f"of a registered tenant (default: {DEFAULT_PARTITION})",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    Config.initialize(logging.getLogger("wme.seed_demo"), {"database_url": database_url()})
    session = Config.db_session
    try:
        partition_key, tenant_uuid = resolve_tenant(session, args.partition)
        rows = build_demo_rows(partition_key, tenant_uuid)
        written = {table: insert_rows(session, table, table_rows) for table, table_rows in rows.items()}
        session.commit()
    except Exception as exc:  # noqa: BLE001 - the run reports, then exits
        session.rollback()
        print(f"seed aborted, transaction rolled back: {exc}", file=sys.stderr)
        return 1
    try:
        counts = partition_counts(session, partition_key)
    finally:
        session.close()
    print(f"Seeded tenant partition {partition_key} (tenant {tenant_uuid})")
    print(f"{'table':<32}{'inserted':>10}{'in partition':>15}")
    for table in MODELS:
        print(f"{table:<32}{written[table]:>10}{counts[table]:>15}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
