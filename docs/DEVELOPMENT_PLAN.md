# Website Engine development plan

## Consolidated platform alignment

This plan covers Website Engine design, implementation and verification. The [platform plan](https://github.com/continuumint/website_management_platform/blob/main/docs/DEVELOPMENT_PLAN.md) defines product gates; the [task tracker](https://github.com/continuumint/website_management_platform/blob/main/docs/PHASE_TASKS.md) records cross-project progress.

### Feature policy and operator assistance

Own versioned tenant feature grants and separate site settings. A platform administrator grants a tenant capability; a tenant administrator requests site enablement only within that grant. Record actor, reason, revision, configuration, dependencies and readiness evidence. Check grants, site setting, current readiness and caller action permission in every protected mutation and dispatch. Revocation blocks new work across sites; regrant never silently reactivates. Keep data and reconcile in-flight effects.

Expose scoped read and draft APIs to the operator assistant through the gateway. Never accept a model-supplied actor or tenant. Keep human decisions and provider execution separate from draft preparation. Return stable denied, stale and conflict results and audit the actual actor without contact data.

| Phase | Engine deliverable | Verification |
|---|---|---|
| 0–1 | Version contracts, migrate feature grants/site settings, enforce RLS and conditional revision updates; integrate readiness and handoff recovery. | T1-03/14/15, P1-01/02/05: two tenants, multiple sites, revoked grants, stale updates, restricted runtime role and original-key receipt lookup. |
| 2 | Store scoped ad connection/readiness references only. Marketing owns campaigns and spend. | ADS-01/02, P2-01: foreign account denied; enabling cannot spend. |
| 3 | Preserve imported raw hashes and lineage, immutable content versions and human decisions; gate edits by feature policy. | IMP-01, REV-01–03: replay import, race reviewers and reject stale subjects. |
| 4 | Bind complete manifest, approved inputs, repository/PR identity and environment to fenced CI claims; retain observations. | P4-02, REL-03/04, DEP-01–04: no claim on changed tree, no pointer regression, reconcile unknown outcomes. |
| 5–6 | Track translation policy and source lineage, required/optional readiness and baseline adoption; preserve authority transitions. | REL-01, IMP-02, P6-01–03: block stale required locales and unreviewed cutover. |
| 7–8 | Persist provenance for insights, proposals and checkpoints; provide scoped assistant tools and destination-specific social intents. | P7-02–04, SOC-01–04: no service approval, duplicate dispatch or foreign task access. |

**Status:** every work package has code and local tests; not approved for public use · **Version:** 1.2 · **Updated:** 2026-12-25

This plan defines what the Engine stores, how it guards that data and what still has to be proven.

| You want to… | Go to |
|---|---|
| Know what the Engine owns | [2. Product priorities and ownership](#2-product-priorities-and-ownership) |
| Understand the data model | [4. Persistence and entities](#4-persistence-and-entities) |
| Know who may do what | [5. Contracts and authorization](#5-contracts-and-authorization) |
| Follow a lead | [6. Lead handoff](#6-lead-handoff-and-local-only-contract) |
| Look up an operation | [8.1 Operations](#81-operations) |
| Check what is delivered | [8.2 Implementation status](#82-implementation-status) |
| Find the test for a rule | [10. Evidence index](#10-evidence-index) |

### Open work

| Item | Why it matters |
|---|---|
| Use a restricted database role | The default stack connects as a superuser, which bypasses row security. |
| Certify Marketing intake | C1, C4 and C5 fail. See the [certification findings](#marketing-certification). |
| Verify recovery on the release revision | The sweep at `3132126` scans only pending records and can query each receipt twice. Require stale `Submitting` recovery and a single consistent lookup before enabling it. |
| Check release contents when freezing | E-06 must reject missing, stale, cross-site or unapproved content. See [section 8.2](#82-implementation-status). |

## 1. Purpose

The Engine is the website platform's system of record. It stores facts, immutable versions, human decisions and recovery evidence. It enforces permissions, tenant isolation, valid references and allowed state changes. Reasoning and provider calls belong to the [Agent](../../website_management_agent_system/docs/DEVELOPMENT_PLAN.md). Views and human decisions belong to the [Workbench](../../website_management_workbench/docs/DEVELOPMENT_PLAN.md).

[Architecture v5](../../../project_drafts/multi_tenant_website_management/multi-tenant-website-management-architecture.md) is the system specification. It is kept outside this repository. Where it names `abacusipllc` as the project location, `continuumint` replaces it.

The code structure follows the Supplier Rating Engine, another project outside this repository. Only its patterns were reused, not its entities, permissions, credentials or status claims.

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

The Engine uses Python, Graphene, SQLAlchemy, PostgreSQL and Alembic, with one file per entity and a repository layer. PostgreSQL is the only backend; any other setting is refused.

The gateway serves class `WebsiteManagementEngine` at `POST /{endpoint_id}/website_management_graphql`. A valid session is required.

The diagram shows the target system. The public relay, live model and provider paths are not delivered.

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

See [AGENTS.md](../AGENTS.md#layout) for the source layout.

## 4. Persistence and entities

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

The [schema snapshot](../schema_snapshot.graphql) is the contract. Consumers are checked against it. The table shows what each group of operations covers; [section 8.1](#81-operations) lists every operation.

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

Marketing's current intake stages a lead for later replay to a CRM. That is not the durable, local-only inbox this platform needs. The Marketing owner must provide:

- Source/policy-aware local-only intake and explicit exclusion from replay, direct forwarding, and enrichment/follow-up paths for this source.
- A unique tenant-scoped transport idempotency key, conflict on changed confirmed payload, atomic lead-plus-receipt commit, and authorized receipt lookup.
- Durable retention, restricted inbox/export, redacted auditing, notifications without PII, backup and restore.
- Verified service permissions and tenant/site mapping; website membership alone grants neither lead PII access nor ad authority.

**Do not work around this by adding a `local_only` flag to a request.** The current service ignores it. Readiness needs both a contract and observed behavior.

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

The phases follow architecture v5. This table sets the acceptance targets. [Section 8.2](#82-implementation-status) says what has been delivered against them.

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

Ad readiness must be provider/account-specific. An earlier review of Marketing found credentials cached by provider only (C28), incomplete live certification for OpenAI Ads and no Google Ads adapter. Marketing's owner must recheck these; nothing in this repository changes them.

### 8.1 Operations

The schema has 31 queries and 35 mutations. A test compares the running schema with the [snapshot](../schema_snapshot.graphql) byte for byte and fails if they differ. After an intended change, run `python scripts/export_graphql_schema.py`, then update these tables.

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

### 8.2 Implementation status

The schema is v0.8 (`e0736e5`). The Workbench mirrors it, and the Agent keeps a pinned copy with a header that records its source. Recheck both after any contract change.

**"Code-complete" means that the named code exists and passes its local tests. It does not mean that the work package is accepted.**

**Next pilot check.** After [Marketing certification](#marketing-certification) and sweep verification, interrupt delivery between the remote commit and local acknowledgement. Restart the worker, look up the original key and verify one receipt, no contact data in the Engine and no CRM activity. Repeat after restore. Keep jobs paused until tenant retention and recovery procedures are approved.

| Work package | Delivered state | Evidence pointer |
|---|---|---|
| E-00 Contracts | Code-complete. Pinned SDL with drift test; role/action matrix and principal policy in code. Owner acceptance of tenant/service contracts (the E-00 done-when) remains an open gate. | `website_management_engine/schema_snapshot.graphql`, `website_management_engine/tests/test_schema_snapshot.py`, `utils/actors.py` |
| E-01 Isolation | Code-complete, PostgreSQL-certified. Migration chain 0001–0007; RLS enabled and forced on 42 tenant tables (checked on a local database); non-superuser, non-owner runtime role `wme_runtime` (NOSUPERUSER, NOBYPASSRLS) exercised by the certification tests. | `migration/alembic/versions/`, `utils/rls.py` (`create_rls_policies` fails hard), `tests/test_postgres_certification.py`; commits 8690789, ac2ef0e |
| E-02 Lead records | Code-complete. Records and guarded mutations with stable-key recovery states; no contact-PII columns or payloads anywhere in the engine (E-PII-01). | `models/postgresql/{site,assistant_config_version,assistant_session,lead_handoff}.py`, `mutations/lead_handoff.py` (`prepareLeadHandoff`, `recordLeadHandoffOutcome`, `reconcileLeadHandoff`); commit 8690789 |
| E-03 Pilot operations | Code-complete at the fixture level: readiness projection, three jobs seeded paused, reconciliation logic. NOT delivered: the live Marketing local-only intake and certified receipt lookup — the E-03 exit gate (§6 register) stays open; live restart/restore with Marketing-local evidence is not rehearsed. | `queries/site_readiness.py` (`siteReadiness`), `rules/{session_expiry,handoff_retention,receipt_reconciliation}.py`; commit 6767bf2 |
| E-04 Ad boundary | Code-complete as scoped connection/readiness references only; the engine carries no campaign, spend, or decision domain. | `models/postgresql/marketing_connection.py`, `queries/marketing_connection.py` |
| E-05 Content governance | Code-complete. Draft/version/import with lineage; human decisions bound to the exact subject and hash. | `mutations/{put_content_draft,create_content_version,import_shadow_content,request_content_review,record_content_decision}.py`; commit a2cc536 |
| E-06 Release integrity | **Partly delivered.** Immutable manifests, fenced runs and signed observations exist. Freezing checks only that each item names an ID, a hash and a version. Still needed: reject content that is missing, stale, unapproved, from another site or has the wrong hash; bind code, dependencies, build settings, workflow, locale policy, assets, redirects, navigation and artifacts; and require valid checks and a new approval when any of these change. | `mutations/release.py`, `models/repositories/release_manifest_repo.py`, `models/repositories/deploy_run_repo.py` |
| E-07 Locales/measurement | Policy versions, artifacts, connections and snapshots exist. Still needed: reject missing or stale required translations at release, and prove source lineage, optional omissions and matching references. Snapshot storage does not collect provider data. | `mutations/locales_seo.py`, `mutations/measurement.py`; commit 1ba0d75 |
| E-08 Improvement/operations | GEO evidence, insights, draft proposals and repository/domain mappings exist. Verify actual provisioning, recovery and offboarding independently. | `mutations/improvement.py`; commit e71d4df |
| E-09 Social | Code-complete at the contract layer. Exact post-hash/destination authorization, one fenced publication claim per (version, destination), fenced verdict recording and reconciliation. NOT delivered: live LinkedIn/X/Bluesky provider execution — real posting is a live-owner action, not yet exercised. | `mutations/social.py` (`linkSocialAccount`, `createSocialPostDraft`, `freezeSocialPostVersion`, `beginSocialPublication`, `recordSocialPublicationObservation`, `reconcileSocialPublication`), `models/repositories/social_publication_repo.py`; commit b88d40d |

### 8.3 Recorded test results

| Date | Suite | Result |
|---|---|---|
| 2026-12-12 | PostgreSQL 16 | 179 passed; all 42 tenant tables had row security enabled and forced |
| Undated | PostgreSQL | 213 tests, as stated in an earlier platform README |
| 2026-12-24 review | Offline | 159 passed, 57 skipped |

The PostgreSQL results used a restricted test role. They do not certify the role that a deployed gateway uses. Repeat them on a disposable database, then check the deployed role itself.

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

Report offline, PostgreSQL and cross-service results separately. SQLite and mock tests cannot prove row security, concurrent writes or provider behavior. For each gate, record the command, environment, versions, sanitized evidence, result and remaining limits.

## 10. Evidence index

These files hold the tests for each scenario in section 9. They are in [`website_management_engine/tests/`](../website_management_engine/tests). Files whose names end in `_pg`, and `test_postgres_certification.py`, need PostgreSQL.

E-LEAD-02 is only partly covered. The tests use simulated receipts.

| Scenario | Test file |
|---|---|
| E-TEN-01 | `test_postgres_certification.py`, `test_phase_1_acceptance.py`, `test_improvement_operations_pg.py`, `test_locales_measurement_pg.py`, `test_social_pg.py` |
| E-AUTH-01 | `test_postgres_certification.py`, `test_phase_1_acceptance.py` |
| E-LEAD-01 | `test_postgres_certification.py`, `test_phase_1_acceptance.py` |
| E-LEAD-02 | `test_phase_1_acceptance.py` |
| E-PII-01 | `test_postgres_certification.py`, `test_phase_1_acceptance.py`, `test_schema_snapshot.py` |
| E-REL-01 | `test_postgres_certification.py`, `test_release_integrity.py` |
| E-OPS-01 | `test_postgres_certification.py`, `test_release_integrity.py`, `test_social_pg.py` |
| E-ANA-01 | `test_locales_measurement.py`, `test_improvement_operations.py`, `test_locales_measurement_pg.py`, `test_improvement_operations_pg.py` |
| E-SOC-01 | `test_social.py`, `test_social_pg.py` |

## 11. Operations and handoff

Define retention separately for session metadata, handoff status, approval evidence and deployment observations. Do not store transcripts or contact details in Website Engine. Approve durations with the tenant before enabling collection. Marketing owns contact deletion; retain only permitted audit evidence.

Back up Website Engine and Marketing Engine independently and rehearse mapped-tenant receipt reconciliation after restore. Set measured RPO/RTO; durable ordinary commit is not a promise of zero loss under a nonzero disaster RPO.

**Owners are still needed for:** the deployed database role, public session binding, Marketing intake, advertising provider certification, model and privacy terms, deployment authorization and social accounts. This plan authorizes no production resource, external post, advertising spend or shared-database migration.

### Consolidated operations and certification

**Database setup.** Use an isolated PostgreSQL 16 instance. The Gateway stack uses `engine-migrate`; do not run a second database on its port. For a standalone test, set a disposable password in `POSTGRES_PASSWORD` and start a local instance:

```sh
docker run -d --name wme-pg -e POSTGRES_USER=wme -e POSTGRES_PASSWORD -e POSTGRES_DB=wme -p 127.0.0.1:5432:5432 postgres:16
docker exec wme-pg pg_isready -U wme
```

Set `DATABASE_URL` to the test owner's `postgresql+psycopg2` URL and run `alembic upgrade head` from `migration/`. Stop if a security policy fails. Run the service as a non-owner without superuser, schema-change or `BYPASSRLS` privileges. Confirm forced row security with positive and cross-tenant negative reads and writes. The bootstrap user cannot prove isolation.

From the project root run `python -m pytest website_management_engine/tests -q` without `TEST_DATABASE_URL` for offline tests. Repeat with `TEST_DATABASE_URL` pointing **only to a disposable database** for concurrency and RLS. The suite rolls back to `0005` and can destroy improvement and social data.

**Recovery decisions**

| Incident | Action and evidence before resuming |
|---|---|
| Marketing outage or lost reply | Stop intake. Record only the original key, scope and state. Use `reconcileLeadHandoff` for pending records with an authorized lookup. A durable receipt permits `Received`; a timeout is not absence. Keep unresolved cases pending, never submit with a new key. |
| Worker stops during `Submitting` | Inspect `leadHandoffList` by recovery state. Require the sweep to include records at least 900 seconds old, skip fresh work and derive state and reference from the same lookup. Without a certified lookup, report only. Verify this on the running revision before relying on automatic recovery. |
| Uncertain deployment or post | Retain the original fence and claim. Ask the account owner to inspect the provider before retrying. Append observations, use `reconcileSocialPublication` for posts and leave delayed or missing evidence unresolved. Lease expiry is not failure. |
| Provider revoked or model unavailable | Stop dispatch, revoke access at the provider, update connection readiness and check outstanding effects. Never substitute an unapproved model or infer revocation from removal of a credential reference. |

**Schedules and retention.** All jobs start paused. An external scheduler must invoke them per tenant only after review and approval. Suggested intervals: `session-expiry` every five minutes, `receipt-reconciliation` every ten minutes and `handoff-retention` daily at 03:00. Set time zone, batch limits, retry bounds and alert thresholds. Proposed retention is 90 days for received/cancelled and 180 days for failed handoffs. The retention job emits deduplicated events, not deletions. Marketing owns contact deletion; keep approvals and observations append-only.

**Restore and offboarding.** Back up with `pg_dump` under an authorized role and protect the dump. Restore to a separate empty database. Recreate grants, verify forced RLS with two tenants, reconcile receipt keys against Marketing's independent restore and compare deployments/posts with provider records. Measure recovery time and data loss before resuming. Offboarding needs owner-approved retention, access revocation and audit export; there is no automated tenant purge or proven restore schedule.

### Marketing certification

**Live intake is blocked.** The 2026-12-12 assessment, repeated 2026-12-23 against `marketing_engine` at `63d82fc`, produced these results:

| Gate | Finding | Required evidence from Marketing |
|---|---|---|
| C1 Concurrent deduplication | Failed: check then insert, non-unique index | Enforce unique `(partition_key, dedupe_key)` with conflict-target upsert or conditional write. Eight simultaneous same-key requests create one row and receipt. Reject changed payloads under the same key. |
| C2 Atomic receipt | Static pass: one store write | Crash during receipt creation leaves no orphan lead. Commit the receipt and lead together. |
| C3 Inbox retention | Static pass: common storage | Read the committed lead through the authorized inbox after restart. Deny foreign tenants. |
| C4 Replay exclusion | Failed: `replay_worker` can reach CRM forwarding | Exclude website sources from replay and direct forwarding. Observe zero CRM calls during retries, restart and recovery. |
| C5 Local-only intake | Failed: no enforced local-only mode | Enforce source policy before provider selection, object mapping and every send. Prove zero external dispatches on intake and lookup. |

From this project root, run `python scripts/certify_marketing_intake.py --reference` to check the harness, then `python scripts/certify_marketing_intake.py --repo <candidate-repo> --json report.json` on an approved candidate. `--criteria C1,C4` narrows a diagnostic run, not the release gate. `UNKNOWN` fails. A static pass checks source structure only; injected test stores and forwarders enable runtime probes. Record the candidate revision, full report, mapped-tenant receipt lookup and restart/restore evidence before requesting approval.
