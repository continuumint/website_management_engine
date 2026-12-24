# Website Management Engine — Development Plan

**Status:** E-00–E-09 have records or API contracts. Local PostgreSQL results do not establish pilot readiness, deployment integrity or provider execution. Prioritize E-03 receipt recovery with Marketing. See the [delivery plan](../../DEVELOPMENT_PLAN.md) and [operations runbook](OPERATIONS_RUNBOOK.md).

**Version:** 1.1 · **Date:** December 23, 2026

**Project:** `C:\Users\bibo7\gitrepo\continuumint\website_management_engine`

## 1. Purpose and planning basis

Build the website platform's gateway-hosted system of record. The engine stores facts, immutable versions, human decisions, and recovery evidence. It enforces authorization, tenant isolation, valid references, and lifecycle transitions. Agent reasoning and provider execution belong to the companion agent system.

Use the architecture plan v5 as the system specification:
[Architecture and delivery plan](C:/Users/bibo7/gitrepo/project_drafts/multi_tenant_website_management/multi-tenant-website-management-architecture.md).
The user's selected project location is `continuumint`; it supersedes the older proposed `abacusipllc` location in that document.

Follow the structure and separation of concerns in
[Supplier Rating Engine development plan](C:/Users/bibo7/gitrepo/abacusipllc/supplier_rating_engine/docs/DEVELOPMENT_PLAN.md).
Reuse patterns after inspecting their current contracts; do not inherit supplier entities, permissions, credentials, deployment settings, or completed-status claims.

Companion plans:
[Agent system](../../website_management_agent_system/docs/DEVELOPMENT_PLAN.md) and
[Workbench](../../website_management_workbench/docs/DEVELOPMENT_PLAN.md).

## 2. Product priorities and ownership

The first usable release supports an assistant on one existing website, visitor-confirmed contact submission, durable local-only storage in the existing Marketing Engine, and an authorized lead inbox. The website remains Git-authoritative. Lead collection must not depend on ads, content migration, analytics, or social delivery.

| Owner | Responsibilities | Boundary |
|---|---|---|
| Website Engine | Website configuration, sessions, handoff metadata, content versions, decisions, release records, analytics evidence and social intent | No lead contact database, campaign domain, model calls, or provider calls |
| Agent system | Bounded knowledge retrieval, confirmed lead handoff, content proposals, integration adapters and recovery | Gateway-only persistence; no human approval authority |
| Workbench | Authenticated views and explicit human decisions | No database or independent workflow authority |
| Existing Marketing Engine | Lead PII, local inbox/receipts, ad drafts, ad approvals, spend policy, execution and reporting | All ad management remains here; CRM forwarding excluded for website leads |
| GitHub Actions | Authorized website build and deployment | Agents do not deploy production directly |

Social posting is website-owned in the later delivery phase, limited initially to LinkedIn, X, and Bluesky. Do not couple it to the old project's unfinished social publishing implementation.

## 3. Architecture and repository conventions

Use Python, Graphene, SQLAlchemy, PostgreSQL and Alembic, following the supplier engine's file-per-entity and repository boundaries. Preserve the gateway deployment hook and module-manifest pattern. PostgreSQL is the first implementation; reject unsupported backends rather than silently falling back to a different store.

The proposed service registration is `wme`, class `WebsiteManagementEngine`, method `website_management_graphql`, with authenticated POST dispatch through `silvaengine_gateway`. Confirm exact gateway initialization, dispatch return type, GraphQL error handling, secret resolution, and principal fields before implementing the manifest.

```mermaid
flowchart LR
    Browser["Operator browser"] --> Workbench["Workbench server"]
    Visitor["Public site visitor"] --> Relay["Site-scoped public relay"]
    Workbench --> Gateway["Authenticated gateway"]
    Relay --> Runtime["Bounded assistant runtime"]
    Runtime --> Gateway
    Gateway --> Engine["Website Engine"]
    Gateway --> Marketing["Existing Marketing Engine"]
    Engine --> WDB[("Website PostgreSQL")]
    Marketing --> MDB[("Marketing database: leads and ads")]
    Runtime --> Models["Approved model provider"]
    CI["Protected GitHub Actions"] --> Hosting["Cloudflare site"]
    Runtime --> Evidence["Provider reads and reconciliation"]
    Evidence --> Gateway
```

All service-to-service operations carry an authorized tenant/site mapping. An arrow through the gateway is not a shared database or cross-service transaction. Public rendering continues from the last deployed site during control-plane outages.

Planned layout:

```text
website_management_engine/
  docs/DEVELOPMENT_PLAN.md
  website_management_engine/
    main.py
    schema.py
    handlers/config.py
    models/postgresql/<entity>.py
    models/repositories/<entity>_repo.py
    types/<entity>.py
    queries/<entity>.py
    mutations/<operation>.py
    utils/actors.py
    utils/rls.py
    tests/
  migration/versions/
  scripts/
  pyproject.toml
```

The tree is proposed structure, not a request to create source files in this documentation-only setup.

## 4. Persistence and entity delivery

Every tenant-owned row includes a gateway-derived partition, stable UUID, timestamps, server-derived actor, and revision where mutable. Use composite tenant-scoped foreign keys, unique constraints, bounded pagination, and explicit lifecycle indexes. Store secret references rather than secrets.

| Delivery | Entities | Integrity requirements |
|---|---|---|
| Lead pilot | Tenant, Site, AssistantConfigVersion, AssistantSession, MarketingConnection, LeadHandoff | Approved configuration; expiring session; verified scope; stable key; no contact payload in handoff |
| Lead pilot foundation | StateTransition, OperationAttempt, OutboxEvent, MonitoringEvent | Atomic local changes and local outbox; redacted evidence; durable retry state |
| Content | ContentCollection, ContentDocument, LocaleContent, ContentVersion, MediaAsset, Teaser, ImportBatch | Immutable snapshots; source provenance; revision checks; repeatable imports |
| Human review | DecisionRequest, ApprovalDecision, HumanAction | Exact subject/hash, action and destination; authenticated human identity |
| Release | ReleaseManifest, CheckRun, PublishRun, DeployRun, ProviderDeployment, WebhookReceipt | Approved byte set; fenced claims; signed/verified observations; replay protection |
| Locale and SEO | TranslationPolicyVersion, Artifact | Source-version lineage; required-locale completeness; deterministic generated output |
| Measurement | AnalyticsConnection, MetricsSnapshot, GEOObservation, ContentInsight, EnhancementProposal | Property authorization; freshness and evidence; no PII; proposals remain drafts |
| Social | SocialAccountConnection, SocialPostDraft, SocialPostVersion, SocialPublication, publication observations | Exact account/version approval; per-destination state and reconciliation |
| Provisioning | DeploymentTarget, GithubRepository, DomainAssignment | Authorized account mapping; no implicit production creation |

`CitationReport` is a read model over GEO observations. Sitemap, `llms.txt`, and hreflang output are generated artifacts. Website campaign tables and lead contact tables are explicitly excluded.

### 4.1 Lead-first ER model

```mermaid
erDiagram
    TENANT ||--o{ SITE : owns
    SITE ||--o{ ASSISTANT_CONFIG_VERSION : configures
    SITE ||--o{ ASSISTANT_SESSION : hosts
    ASSISTANT_CONFIG_VERSION ||--o{ ASSISTANT_SESSION : pins
    SITE ||--o{ MARKETING_CONNECTION : authorizes
    ASSISTANT_SESSION ||--o{ LEAD_HANDOFF : coordinates
    MARKETING_CONNECTION ||--o{ LEAD_HANDOFF : scopes
    LEAD_HANDOFF {
        string submission_key
        string confirmed_payload_hmac
        string consent_policy_version
        string remote_receipt_reference
        string recovery_state
    }
    MARKETING_CONNECTION {
        string mapped_endpoint
        string mapped_partition
        string contract_version
        string readiness_evidence
    }
```

Marketing Engine's lead record is a remote service resource, not a foreign key across databases. Record source/site/session correlation without copying contact fields or transcript into website audit records.

### 4.2 Content, evidence and distribution ER model

```mermaid
erDiagram
    SITE ||--o{ CONTENT_DOCUMENT : owns
    CONTENT_DOCUMENT ||--o{ LOCALE_CONTENT : localizes
    LOCALE_CONTENT ||--o{ CONTENT_VERSION : snapshots
    CONTENT_VERSION ||--o{ DECISION_REQUEST : reviewed_by
    DECISION_REQUEST ||--o{ APPROVAL_DECISION : records
    RELEASE_MANIFEST ||--o{ RELEASE_ITEM : includes
    CONTENT_VERSION ||--o{ RELEASE_ITEM : selected_by
    RELEASE_MANIFEST ||--o{ DEPLOY_RUN : authorizes
    DEPLOY_RUN ||--o{ PROVIDER_DEPLOYMENT : observes
    SITE ||--o{ METRICS_SNAPSHOT : measures
    SITE ||--o{ GEO_OBSERVATION : samples
    METRICS_SNAPSHOT ||--o{ CONTENT_INSIGHT : supports
    GEO_OBSERVATION ||--o{ CONTENT_INSIGHT : supports
    CONTENT_INSIGHT ||--o{ ENHANCEMENT_PROPOSAL : motivates
    CONTENT_VERSION ||--o{ ENHANCEMENT_PROPOSAL : baseline
    SITE ||--o{ SOCIAL_POST_VERSION : owns
    SOCIAL_POST_VERSION ||--o{ SOCIAL_PUBLICATION : targets
    APPROVAL_DECISION ||--o{ SOCIAL_PUBLICATION : authorizes
```

`ReleaseItem` represents a manifest membership relation. Model insight/evidence associations as explicit joins where cardinality requires multiple sources; the diagram simplifies these logical associations.

## 5. Contracts and authorization

Define a versioned schema snapshot and shared fixtures before consumers implement against it. The following operation groups are proposed interfaces, not claims that gateway endpoints already exist.

| Group | Reads | Mutations and guards |
|---|---|---|
| Sites/configuration | Sites, active configuration, readiness | Create site; version and approve config; activate only after pilot gates |
| Sessions/handoffs | Bound-session status, receipt metadata | Create/expire session; prepare handoff; append outcome/reconciliation evidence |
| Content | Documents, drafts, snapshots, lineage | Revision-checked draft edits; immutable version creation; shadow import |
| Decisions | Pending requests and history | Request review; record exact-subject decision as authorized person |
| Releases | Manifests, checks, deployment evidence | Freeze manifest; authorize target; claim/renew/complete with fence |
| Analytics/GEO | Evidence, source freshness, insight lineage | Record bounded snapshots/observations; create evidence-linked proposal |
| Social | Drafts, variants, destination readiness and receipts | Freeze version; approve destination; claim/observe publication |

Derive actors and partitions from verified gateway context. Never accept `approved_by`, roles, tenant identity, or a public endpoint selector as user-controlled authority. Reject agents and schedulers at human decision endpoints, even if they carry a misleading human role.

Enable and force PostgreSQL RLS on every tenant table, use a runtime role without superuser/BYPASSRLS, and set transaction-local tenant context. Test connection reuse and rollback so scope cannot leak. Tenant-key caches, object paths, DataLoaders, and job dedupe are part of the isolation boundary.

## 6. Lead handoff and local-only contract

The inspected old intake stages a lead for later CRM replay; it is not yet the required durable local inbox contract. The Marketing Engine owner must provide:

- Source/policy-aware local-only intake and explicit exclusion from replay, direct forwarding, and enrichment/follow-up paths for this source.
- A unique tenant-scoped transport idempotency key, conflict on changed confirmed payload, atomic lead-plus-receipt commit, and authorized receipt lookup.
- Durable retention, restricted inbox/export, redacted auditing, notifications without PII, backup and restore.
- Verified service permissions and tenant/site mapping; website membership alone grants neither lead PII access nor ad authority.

Do not enable intake against the unsafe legacy operation by adding an unverified `local_only` flag to a request. Capability readiness must be supported by contract and observed behavior.

```mermaid
sequenceDiagram
    participant V as Visitor
    participant R as Public relay
    participant A as Agent runtime
    participant W as Website Engine via gateway
    participant M as Marketing Engine via gateway
    V->>R: Confirm exact fields and contact purpose
    R->>A: Bound session and confirmed revision
    A->>W: Prepare stable key and non-PII HMAC
    W-->>A: Prepared handoff
    A->>M: Certified local-only intake with same key
    alt Commit and receipt confirmed
        M-->>A: Durable receipt
        A->>W: Record receipt and received outcome
        A-->>R: Received
    else Response lost or timeout
        A->>W: Record pending reconciliation
        A->>M: Lookup receipt under mapped tenant and same key
        M-->>A: Committed receipt or explicit absence
        A->>W: Record reconciled state
        A-->>R: Received, pending, or resubmission needed
    end
```

An uncertain write is never acknowledged as success. Exact retry uses the original key; an email alone is not a transport dedupe identity. If confirmed fields were not retained and no remote commit exists, require a new visitor review rather than reconstructing PII from logs.

## 7. Lifecycle, outbox and recovery

```mermaid
stateDiagram-v2
    [*] --> Prepared
    Prepared --> Submitting
    Prepared --> Cancelled
    Submitting --> Received: durable receipt
    Submitting --> PendingReconciliation: outcome unknown
    Submitting --> Failed: definite rejection
    PendingReconciliation --> Received: receipt found
    PendingReconciliation --> Failed: absence established
    Failed --> Prepared: explicit safe recovery
    Received --> [*]
    Cancelled --> [*]
```

Content approval, publish authorization, social publication and ad decisions remain separate domain transitions. Website approval cannot authorize ad spend. Enforce manifest completeness and hash binding before publishing; edits, destination changes, policy changes and stale translation sources invalidate affected authorization.

Commit domain changes, audit and local outbox atomically. Use unique dedupe constraints and compare-and-set revisions. Fenced leases reject stale workers. Unknown provider outcomes remain reconciliation work; lease expiry alone does not prove a write failed. Provider callbacks require signature verification, replay protection, tenant/resource matching and append-only observations.

## 8. Delivery backlog and dependencies

System phases follow architecture v5. The table defines acceptance targets; §8.1 distinguishes them from the implementation.

| Work package | System phase | Deliverables | Done when |
|---|---|---|---|
| E-00 Contracts | 0 | Reference revisions, role/action matrix, gateway fixture, schema snapshot, Marketing gap register | Owners accept tenant and service contracts; unresolved gates visible |
| E-01 Isolation | 0–1 | PostgreSQL foundation, Alembic migrations, RLS, repositories, principal policy, audit | Two-tenant runtime-role tests and migration/rollback checks pass |
| E-02 Lead records | 1 | Site/config/session/mapping/handoff records and guarded operations | Stable handoff and recovery work without storing contact PII |
| E-03 Pilot operations | 1 | Readiness projection, expiry/retention jobs, receipt reconciliation, operator health | Restart/restore tests pass with Marketing local-only evidence |
| E-04 Ad boundary | 2 | Scoped connection/readiness references only | Marketing owns every campaign/decision; no competing domain |
| E-05 Content governance | 3 | Draft/version/import models, human requests/decisions and lineage | Immutable approval, revision races and shadow-import replay pass |
| E-06 Release integrity | 4 | Manifest, claims, checks, outbox, deployment and callback records | Stale-fence/hash failures denied; unknown outcomes reconciled |
| E-07 Locales/measurement | 5–6 | Translation policy, analytics connection/snapshots, cutover evidence | Required locales and reference reconciliation accepted |
| E-08 Improvement/operations | 7 | GEO evidence, insights, proposals, provisioning and recovery records | Evidence provenance and offboarding/restore gates pass |
| E-09 Social | 8 | Exact-version/account decisions, publication intents/observations | LinkedIn/X/Bluesky isolation and partial/unknown outcomes tested |

Ad readiness must be provider/account-specific. Prior review identified provider-only credential caching (C28), incomplete live OpenAI Ads certification and no Google Ads adapter. Treat these as Marketing Engine gates to reverify, not changes delivered in this repository.

### 8.1 Operations enumeration

The GraphQL schema surface is frozen in `website_management_engine/schema_snapshot.graphql`. `website_management_engine/tests/test_schema_snapshot.py` is the byte-deterministic drift guard and the structured-error contract test (`FORBIDDEN`, `STALE_SUBJECT`, `CONFLICT`, `PENDING_RECONCILIATION`); it fails the build when the SDL diverges from `WebsiteManagementEngine.build_graphql_schema()`. Regenerate with `python scripts/export_graphql_schema.py`. The 31 root `Query` fields and 35 root `Mutation` fields are enumerated below by domain with their declared argument lists.

**Sites/Assistant**

| Operation | Kind | Arguments |
|---|---|---|
| `ping` | query | – |
| `siteReadiness` | query | `siteId: ID!` |
| `site` | query | `siteUuid: String` |
| `siteList` | query | `pageNumber: Int`, `limit: Int`, `origin: String`, `authorityMode: String` |
| `assistantConfigVersionsBySite` | query | `siteUuid: String`, `status: String`, `pageNumber: Int`, `limit: Int` |
| `createSite` | mutation | `allowedLocales: [String]`, `authorityMode: String`, `origin: String!`, `sourceLocale: String` |
| `putAssistantConfigVersion` | mutation | `allowedLeadFields: [String]`, `allowedTools: [String]`, `consentPolicyVersion: String!`, `disclosure: GenericScalar`, `knowledgeScope: GenericScalar`, `modelName: String!`, `modelProvider: String!`, `modelTermsVersion: String!`, `sessionExpiryPolicy: GenericScalar`, `siteUuid: String!` |
| `activateAssistantConfig` | mutation | `configVersionUuid: String!`, `expectedRevision: Int`, `siteUuid: String!` |

**Sessions/Handoffs**

| Operation | Kind | Arguments |
|---|---|---|
| `marketingConnectionsBySite` | query | `siteUuid: String`, `status: String`, `pageNumber: Int`, `limit: Int` |
| `leadHandoff` | query | `handoffUuid: String` |
| `leadHandoffList` | query | `recoveryState: String`, `sessionUuid: String`, `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `stateTransitionsBySubject` | query | `entityType: String`, `entityUuid: String`, `pageNumber: Int`, `limit: Int` |
| `createAssistantSession` | mutation | `siteUuid: String!`, `token: String!` |
| `expireAssistantSession` | mutation | `expectedRevision: Int`, `sessionUuid: String!` |
| `prepareLeadHandoff` | mutation | `confirmedPayload: GenericScalar!`, `consentPolicyVersion: String!`, `submissionKey: String`, `token: String!` |
| `recordLeadHandoffOutcome` | mutation | `expectedRevision: Int`, `handoffUuid: String!`, `outcome: String!`, `remoteReceiptReference: String` |
| `reconcileLeadHandoff` | mutation | `expectedRevision: Int`, `handoffUuid: String!`, `receiptFound: Boolean`, `remoteReceiptReference: String` |

**Content**

| Operation | Kind | Arguments |
|---|---|---|
| `contentDocument` | query | `documentUuid: ID!` |
| `contentDocumentList` | query | `siteUuid: String`, `documentType: String`, `pageNumber: Int`, `limit: Int` |
| `contentDocumentVersionsByDocument` | query | `documentUuid: ID!`, `pageNumber: Int`, `limit: Int` |
| `putContentDraft` | mutation | `collectionUuid: String`, `content: JSONString!`, `documentType: String`, `documentUuid: String`, `expectedRevision: Int`, `locale: String`, `siteUuid: String`, `slug: String`, `title: String` |
| `createContentVersion` | mutation | `content: JSONString`, `documentUuid: String!`, `locale: String`, `sourceHash: String`, `sourceRef: String`, `sourceType: String` |
| `importShadowContent` | mutation | `documents: [JSONString]!`, `pinnedCommit: String!`, `siteUuid: String!`, `sourceHash: String!`, `sourceRef: String`, `sourceType: String` |

**Decisions**

| Operation | Kind | Arguments |
|---|---|---|
| `decisionRequestList` | query | `status: String`, `pageNumber: Int`, `limit: Int` |
| `requestContentReview` | mutation | `requestType: String`, `subjectType: String`, `subjectUuid: String!` |
| `recordContentDecision` | mutation | `action: String!`, `approvedBy: String`, `destination: String`, `expectedRevision: Int`, `requestUuid: String!`, `subjectHash: String!` |

**Releases**

| Operation | Kind | Arguments |
|---|---|---|
| `releaseManifest` | query | `manifestUuid: ID!` |
| `releaseManifestList` | query | `status: String`, `pageNumber: Int`, `limit: Int` |
| `releaseItemsByManifest` | query | `manifestUuid: ID!`, `pageNumber: Int`, `limit: Int` |
| `deployRunsByManifest` | query | `manifestUuid: ID!`, `pageNumber: Int`, `limit: Int` |
| `freezeReleaseManifest` | mutation | `items: [String]!`, `siteUuid: String!`, `targetUuid: String!`, `title: String!` |
| `beginDeployRun` | mutation | `expectedManifestHash: String!`, `manifestUuid: ID!` |
| `renewDeployLease` | mutation | `deployRunUuid: ID!`, `fenceToken: String!` |
| `completeDeployRun` | mutation | `deployRunUuid: ID!`, `evidence: JSONString`, `fenceToken: String!`, `outcome: String!` |
| `appendProviderDeployment` | mutation | `deployRunUuid: ID!`, `fenceToken: String!`, `observation: JSONString!`, `signature: String!` |

**Analytics/GEO**

| Operation | Kind | Arguments |
|---|---|---|
| `translationPolicyForSite` | query | `siteUuid: String!` |
| `artifactList` | query | `siteUuid: String`, `kind: String`, `pageNumber: Int`, `limit: Int` |
| `analyticsConnectionList` | query | `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `metricsSnapshotList` | query | `siteUuid: String`, `source: String`, `pageNumber: Int`, `limit: Int` |
| `geoObservationList` | query | `siteUuid: String`, `status: String`, `pageNumber: Int`, `limit: Int` |
| `contentInsightList` | query | `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `enhancementProposalList` | query | `siteUuid: String`, `status: String`, `pageNumber: Int`, `limit: Int` |
| `insightEvidenceForInsight` | query | `insightUuid: ID!`, `pageNumber: Int`, `limit: Int` |
| `putTranslationPolicyVersion` | mutation | `expectedRevision: Int`, `optionalLocales: [String]!`, `requiredLocales: [String]!`, `siteUuid: String!`, `staleAfterHours: Int` |
| `putArtifact` | mutation | `content: String!`, `generatedFromContentVersionUuids: [String]!`, `generatedFromPolicyUuid: String`, `kind: String!`, `locale: String`, `siteUuid: String!` |
| `createAnalyticsConnection` | mutation | `credentialRef: String!`, `duplicateWindowHours: Int`, `mappingNotes: JSONString`, `propertyRef: String!`, `siteUuid: String!`, `source: String!` |
| `recordMetricsSnapshot` | mutation | `analyticsConnectionUuid: String!`, `complete: Boolean!`, `data: JSONString!`, `missingSources: [String]!`, `siteUuid: String!`, `source: String!`, `timezone: String!`, `windowEnd: DateTime`, `windowStart: DateTime` |
| `recordGeoObservation` | mutation | `citationRefs: [String]!`, `evidenceNotes: JSONString`, `locale: String`, `observedAt: DateTime`, `queryCohort: String!`, `siteUuid: String!`, `status: String!`, `surface: String` |
| `createContentInsight` | mutation | `baselineContentVersionUuid: String`, `baselineWindowEnd: DateTime`, `baselineWindowStart: DateTime`, `comparisonWindowEnd: DateTime`, `comparisonWindowStart: DateTime`, `confounderNotes: JSONString`, `geoObservationUuids: [String]!`, `hypothesis: String!`, `metricsSnapshotUuids: [String]!`, `siteUuid: String!` |
| `createEnhancementProposal` | mutation | `baselineContentVersionUuid: String!`, `insightUuid: String!`, `limitations: JSONString`, `proposedText: String!`, `siteUuid: String!`, `targetContentVersionUuid: String` |
| `acceptEnhancementProposal` | mutation | `approvedBy: String`, `expectedRevision: Int`, `proposalUuid: ID!` |

**Social**

| Operation | Kind | Arguments |
|---|---|---|
| `socialPostDraftsBySite` | query | `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `socialPostVersionsByDraft` | query | `draftUuid: ID!`, `pageNumber: Int`, `limit: Int` |
| `socialPublicationsByVersion` | query | `versionUuid: ID!`, `pageNumber: Int`, `limit: Int` |
| `socialAccountsBySite` | query | `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `linkSocialAccount` | mutation | `accountHandle: String!`, `credentialRef: String!`, `duplicateWindowHours: Int`, `mappingNotes: JSONString`, `platform: String!`, `siteUuid: String!` |
| `createSocialPostDraft` | mutation | `body: String!`, `linkMetadata: JSONString`, `mediaRefs: [String]!`, `platform: String!`, `siteUuid: String!` |
| `freezeSocialPostVersion` | mutation | `draftUuid: ID!`, `expectedDraftRevision: Int` |
| `beginSocialPublication` | mutation | `destination: String!`, `expectedPostHash: String!`, `versionUuid: ID!` |
| `recordSocialPublicationObservation` | mutation | `fenceToken: String!`, `observation: JSONString!`, `providerRefs: [String]!`, `publicationUuid: ID!`, `result: String!`, `signature: String` |
| `reconcileSocialPublication` | mutation | `evidence: JSONString`, `fenceToken: String!`, `finding: String!`, `providerRefs: [String]!`, `publicationUuid: ID!` |

**Provisioning**

| Operation | Kind | Arguments |
|---|---|---|
| `githubRepositoryList` | query | `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `domainAssignmentList` | query | `siteUuid: String`, `pageNumber: Int`, `limit: Int` |
| `linkGithubRepository` | mutation | `duplicateWindowHours: Int`, `mappingNotes: JSONString`, `repoName: String!`, `repoOwner: String!`, `siteUuid: String!` |
| `assignDomain` | mutation | `domain: String!`, `duplicateWindowHours: Int`, `mappingNotes: JSONString`, `provider: String!`, `siteUuid: String!` |

**Tenant Admin**

| Operation | Kind | Arguments |
|---|---|---|
| `createTenant` | mutation | `hmacSecretRef: String!`, `status: String`, `tenantName: String!` |

### 8.2 Implementation and remaining checks

The Engine schema is v0.8 (`e0736e5`). Workbench mirrors the schema; the Agent fixture adds a provenance header. Recheck both consumers after any contract change. In this table “code-complete” refers only to the named implementation, not to phase acceptance.

**Next pilot check:** after [Marketing certification](MARKETING_CERTIFICATION.md), interrupt delivery between the remote commit and local acknowledgement. Restart the worker, look up the original key and verify one receipt, no contact data in the Engine and no CRM activity. Repeat after restore. Keep jobs paused until tenant retention and recovery procedures are approved.

| Work package | Delivered state | Evidence pointer |
|---|---|---|
| E-00 Contracts | Code-complete. Pinned SDL with drift test; role/action matrix and principal policy in code. Owner acceptance of tenant/service contracts (the E-00 done-when) remains an open gate. | `website_management_engine/schema_snapshot.graphql`, `website_management_engine/tests/test_schema_snapshot.py`, `utils/actors.py` |
| E-01 Isolation | Code-complete, PostgreSQL-certified. Migration chain 0001–0007; RLS enabled and forced on 42 tenant tables (verified live on the `wme-pg` container); non-superuser, non-owner runtime role `wme_runtime` (NOSUPERUSER, NOBYPASSRLS) exercised by the certification tests. | `migration/alembic/versions/`, `utils/rls.py` (`create_rls_policies` fails hard), `tests/test_postgres_certification.py`; commits 8690789, ac2ef0e |
| E-02 Lead records | Code-complete. Records and guarded mutations with stable-key recovery states; no contact-PII columns or payloads anywhere in the engine (E-PII-01). | `models/postgresql/{site,assistant_config_version,assistant_session,lead_handoff}.py`, `mutations/lead_handoff.py` (`prepareLeadHandoff`, `recordLeadHandoffOutcome`, `reconcileLeadHandoff`); commit 8690789 |
| E-03 Pilot operations | Code-complete at the fixture level: readiness projection, three jobs seeded paused, reconciliation logic. NOT delivered: the live Marketing local-only intake and certified receipt lookup — the E-03 exit gate (§6 register) stays open; live restart/restore with Marketing-local evidence is not rehearsed. | `queries/site_readiness.py` (`siteReadiness`), `rules/{session_expiry,handoff_retention,receipt_reconciliation}.py`; commit 6767bf2 |
| E-04 Ad boundary | Code-complete as scoped connection/readiness references only; the engine carries no campaign, spend, or decision domain. | `models/postgresql/marketing_connection.py`, `queries/marketing_connection.py` |
| E-05 Content governance | Code-complete. Draft/version/import with lineage; human decisions bound to the exact subject and hash. | `mutations/{put_content_draft,create_content_version,import_shadow_content,request_content_review,record_content_decision}.py`; commit a2cc536 |
| E-06 Release integrity | Immutable manifests, fenced runs and signed observations exist. At freeze, resolve each content reference and reject missing, cross-site, stale, wrong-hash or unapproved versions. Bind code, dependencies, build configuration, workflow, locale policy, assets, redirects, navigation and artifacts. Require valid checks and renewed approval for changed inputs before deployment. | `mutations/release.py`, `models/repositories/release_manifest_repo.py`, `models/repositories/deploy_run_repo.py` |
| E-07 Locales/measurement | Policy versions, artifacts, connections and snapshots exist. Reject missing or stale required translations at release; prove source lineage, optional omissions and reference parity. Snapshot storage does not collect provider data. | `mutations/locales_seo.py`, `mutations/measurement.py`; commit 1ba0d75 |
| E-08 Improvement/operations | GEO evidence, insights, draft proposals and repository/domain mappings exist. Verify actual provisioning, recovery and offboarding independently. | `mutations/improvement.py`; commit e71d4df |
| E-09 Social | Code-complete at the contract layer. Exact post-hash/destination authorization, one fenced publication claim per (version, destination), fenced verdict recording and reconciliation. NOT delivered: live LinkedIn/X/Bluesky provider execution — real posting is a live-owner action, not yet exercised. | `mutations/social.py` (`linkSocialAccount`, `createSocialPostDraft`, `freezeSocialPostVersion`, `beginSocialPublication`, `recordSocialPublicationObservation`, `reconcileSocialPublication`), `models/repositories/social_publication_repo.py`; commit b88d40d |

Historical evidence (December 12, 2026): the local PostgreSQL 16 suite recorded 179 passes and 15 warnings; all 42 tenant tables had RLS enabled and forced. Repeat the tests on a disposable migrated database and check the actual gateway runtime role before accepting a deployment. The local result does not certify that role.

## 9. Validation and release evidence

| Scenario | Required evidence |
|---|---|
| E-TEN-01 | Foreign-tenant IDs, joins, pagination, caches, job claims and connection reuse disclose no records |
| E-AUTH-01 | Forged actor, agent human-role claim, stale subject and wrong destination decisions rejected |
| E-LEAD-01 | Concurrent same-key retries produce one remote receipt; changed confirmed payload conflicts |
| E-LEAD-02 | Gateway timeout, worker crash and restore reconcile honestly; zero website-source CRM calls |
| E-PII-01 | Contact fields/transcripts absent from website tables, events, logs, metrics and analytics fixtures |
| E-REL-01 | Release bytes, hashes, locale policy and target exactly match authorization |
| E-OPS-01 | Expired/stale fence cannot complete; unknown write cannot be blindly retried |
| E-ANA-01 | Missing/stale sources remain explicit; GEO unavailability never becomes a zero citation metric |
| E-SOC-01 | Changed account/version invalidates approval; partial publication remains per destination |

Keep unit, PostgreSQL integration and cross-service evidence separate. SQLite or mock tests cannot certify RLS, concurrent production writes or provider behavior. Record command, environment, reference versions, sanitized evidence, result and remaining limits for each gate.

## 10. Evidence index

Absolute paths to the test files that prove each §9 scenario row. Paths are rooted at `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\`.

| Scenario | Test file |
|---|---|
| E-TEN-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_postgres_certification.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_phase_1_acceptance.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_improvement_operations_pg.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_locales_measurement_pg.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_social_pg.py` |
| E-AUTH-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_postgres_certification.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_phase_1_acceptance.py` |
| E-LEAD-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_postgres_certification.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_phase_1_acceptance.py` |
| E-LEAD-02 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_phase_1_acceptance.py` |
| E-PII-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_postgres_certification.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_phase_1_acceptance.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_schema_snapshot.py` |
| E-REL-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_postgres_certification.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_release_integrity.py` |
| E-OPS-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_postgres_certification.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_release_integrity.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_social_pg.py` |
| E-ANA-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_locales_measurement.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_improvement_operations.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_locales_measurement_pg.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_improvement_operations_pg.py` |
| E-SOC-01 | `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_social.py`, `C:\Users\bibo7\gitrepo\continuumint\website_management_engine\website_management_engine\tests\test_social_pg.py` |

## 11. Operations and handoff

Define retention separately for session metadata, handoff status, approval evidence and deployment observations. Do not store transcripts or contact details in Website Engine. Approve durations with the tenant before enabling collection. Marketing owns contact deletion; retain only permitted audit evidence.

Back up Website Engine and Marketing Engine independently and rehearse mapped-tenant receipt reconciliation after restore. Set measured RPO/RTO; durable ordinary commit is not a promise of zero loss under a nonzero disaster RPO.

Before implementation, assign owners for gateway identity, PostgreSQL/runtime role, public-session binding, Marketing local intake, ad provider certification, model/privacy terms, CI authorization and social accounts. Evidence ownership follows the service boundary. No production resource creation, external posting, ad spend, database migration, or existing-project remediation is authorized by creating this plan.

Operational procedures for this section are delivered in [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md): environment setup, unknown-write reconciliation, account/provider revocation, unavailable-service behavior, retention, and offboarding/restore gates. Items marked there are live-owner actions the engine deliberately leaves outside its scope.
