# -*- coding: utf-8 -*-
"""siteReadiness projection (S3-1): computed from recorded evidence
only (plan §6 / plan §8 E-03).

Nothing here is a stored flag and nothing defaults to green:

- ``configVersionState`` derives from the site's
  ``active_config_version_uuid`` pointer and the recorded
  AssistantConfigVersion status: pointer absent = ``draft``; recorded
  ``active`` = ``active``; recorded ``retired`` (or a pointer to no
  recorded version at all) = ``expired``; any other recorded status
  (a version that never activated) = ``draft``. A non-``active``
  state opens the ``assistant-config-not-active`` gate.
- ``marketingConnectionState`` derives from recorded
  MarketingConnection rows: none = ``missing``; none active but some
  recorded = ``blocked``; at least one active = ``active``. A
  missing/blocked mapping opens the ``marketing-connection-missing``
  / ``marketing-connection-blocked`` gate.
- ``intakeCertified`` is True only when an active connection's
  recorded ``readiness_evidence`` certifies the local-only intake
  capability. Absent evidence is not silence here: every required
  Marketing capability not certified by evidence opens its named gate
  (``marketing-intake-certification`` for local-only intake). The
  capability list is the S0-4 register in code form; certification
  additionally requires a non-empty recorded ``contract_version``.
- Operator health counts are MonitoringEvent / OperationAttempt
  aggregates (status counts only; plan §10 redaction: no detail
  payloads, triggers and subject hashes stay inside the events).

The projection reads through the repository boundary only.
"""
from __future__ import print_function

__author__ = "bibow"

import datetime

from ..models.repositories import get_repo
from ..types.site_readiness import SiteReadinessType
from ..utils.errors import TENANT_SCOPE_INVALID, EngineError

# S0-4 Marketing register, in code form: (capability name, gate name
# when uncertified). Local-only intake's gate keeps the contract name.
REQUIRED_MARKETING_CAPABILITIES = (
    ("lead_intake_local_only", "marketing-intake-certification"),
    ("lead_intake_idempotency", "marketing-capability:lead-intake-idempotency"),
    (
        "lead_retention_restricted",
        "marketing-capability:lead-retention-restricted",
    ),
    (
        "service_permissions_verified",
        "marketing-capability:service-permissions-verified",
    ),
)

# Operator-health window for "recent" failures (documented default).
RECENT_FAILURE_LOOKBACK_SECONDS = 24 * 3600

INTAKE_CAPABILITY = "lead_intake_local_only"
INTAKE_GATE = "marketing-intake-certification"


def certified_capabilities(evidence, contract_version=None) -> frozenset:
    """Capability names certified by *recorded evidence* only.

    Accepts evidence stored in any of these recorded shapes:

    - ``{"capabilities": {"<name>": {"certified": True, ...}}}`` —
    - ``{"capabilities": ["<name>", ...]}`` (recorded by a prior
      observation),
    - flat ``{"<name>": {"certified": True, ...}}``.

    A name is certified when it appears in such a list or its recorded
    value is a mapping with a truthy ``certified`` entry. Status
    columns, other rows' flags, and defaults never contribute. When a
    non-``None`` ``contract_version`` is passed, a falsy recorded
    version disqualifies the connection entirely: certification must
    state the contract it was observed under.
    """
    if not isinstance(evidence, dict) or not evidence:
        return frozenset()
    if contract_version is not None and not str(contract_version).strip():
        return frozenset()
    capabilities = evidence.get("capabilities", evidence)
    if isinstance(capabilities, (list, tuple, set)):
        return frozenset(str(name) for name in capabilities if name)
    if not isinstance(capabilities, dict):
        return frozenset()
    certified = set()
    for name, value in capabilities.items():
        if name != "certified" and isinstance(value, dict):
            is_certified = bool(value.get("certified"))
        else:
            is_certified = bool(value)
        if is_certified and name:
            certified.add(str(name))
    return frozenset(certified)


def resolve_site_readiness(info, site_id=None, **kwargs):
    """siteReadiness(siteId): the pilot-gate projection (S3-1)."""
    context = getattr(info, "context", None) or {}
    partition = context.get("partition_key")
    if not partition:
        raise EngineError(
            TENANT_SCOPE_INVALID,
            "siteReadiness requires a gateway-derived tenant context; "
            "the partition is never accepted from the caller",
        )
    site_ref = str(site_id or "").strip()
    if not site_ref:
        raise EngineError(
            TENANT_SCOPE_INVALID,
            "siteReadiness requires siteId",
        )
    site = get_repo("site").get_row_by_origin_or_uuid(partition, site_ref)
    if site is None:
        return None

    now = datetime.datetime.now(datetime.timezone.utc)
    config_state, config_gates = _config_version_state(
        partition, site.active_config_version_uuid
    )
    connection_state, connection_gates, intake = _marketing_state(
        partition, site.site_uuid
    )
    gates = sorted(set(config_gates) | set(connection_gates))

    return SiteReadinessType(
        site_id=site.site_uuid,
        config_version_state=config_state,
        marketing_connection_state=connection_state,
        intake_certified=intake,
        open_gates=gates,
        expired_sessions=get_repo("assistant_session").count_expired_before(
            partition_key=partition, site_uuid=site.site_uuid, now=now
        ),
        pending_reconciliations=get_repo("lead_handoff").count_by_state(
            partition_key=partition,
            site_uuid=site.site_uuid,
            recovery_state="PendingReconciliation",
        ),
        open_monitoring_events=get_repo("monitoring_event").count_for_site(
            partition_key=partition, site_uuid=site.site_uuid, status="open"
        ),
        recent_failed_attempts=get_repo(
            "operation_attempt"
        ).count_failures_since(
            partition_key=partition,
            site_uuid=site.site_uuid,
            since=now
            - datetime.timedelta(seconds=RECENT_FAILURE_LOOKBACK_SECONDS),
        ),
    )


def _config_version_state(partition, pointer):
    """""(state, gates) from the recorded pointer and version status."""
    if not pointer:
        return "draft", ["assistant-config-not-active"]
    version = get_repo("assistant_config_version").get(
        partition_key=partition, config_version_uuid=pointer
    )
    if version is None:
        # A pointer to no recorded version is drift, not a green
        # default: report it honestly as expired.
        return "expired", ["assistant-config-not-active"]
    status = version.get("status")
    if status == "active":
        return "active", []
    if status == "retired":
        return "expired", ["assistant-config-not-active"]
    # A pointer at a version that never activated (draft/approved) is
    # still a not-activated configuration.
    return "draft", ["assistant-config-not-active"]


def _marketing_state(partition, site_uuid):
    """(state, gates, intake_certified) from recorded rows only."""
    rows = get_repo("marketing_connection").list_rows_for_site(
        partition_key=partition, site_uuid=site_uuid
    )
    gates = []
    active = [row for row in rows if row.status == "active"]
    if active:
        state = "active"
    elif rows:
        state = "blocked"
        gates.append("marketing-connection-blocked")
    else:
        state = "missing"
        gates.append("marketing-connection-missing")

    certified: set = set()
    for row in active:
        certified |= set(
            certified_capabilities(
                getattr(row, "readiness_evidence", None) or {},
                contract_version=row.contract_version,
            )
        )
    intake = INTAKE_CAPABILITY in certified
    for capability, gate in REQUIRED_MARKETING_CAPABILITIES:
        if capability not in certified:
            gates.append(gate)
    return state, gates, intake


__all__ = ["resolve_site_readiness", "certified_capabilities"]
