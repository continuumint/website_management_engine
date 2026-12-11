# -*- coding: utf-8 -*-
"""Backend dispatch boundary: ``get_repo(entity_type)`` (plan §3 pattern).

Only the ``postgresql`` backend is registered; unsupported backends
raise instead of silently switching stores (plan §3). Repositories are
registered lazily on first access so ``Base.table_prefix`` is
configured before models are imported.
"""
from __future__ import print_function

__author__ = "bibow"

import threading
from typing import Any, Dict

from ..repositories.base import EntityRepository

ENTITY_TYPES = (
    "tenant",
    "site",
    "assistant_config_version",
    "assistant_session",
    "marketing_connection",
    "lead_handoff",
    "state_transition",
    "operation_attempt",
    "outbox_event",
    "monitoring_event",
    "content_collection",
    "content_document",
    "locale_content",
    "content_version",
    "media_asset",
    "teaser",
    "import_batch",
    "decision_request",
    "approval_decision",
    "deployment_target",
    "release_manifest",
    "release_item",
    "check_run",
    "deploy_run",
    "provider_deployment",
    "translation_policy_version",
    "artifact",
    "analytics_connection",
    "metrics_snapshot",
    "webhook_receipt",
    "human_action",
)

_repo_registry: Dict[str, Dict[str, EntityRepository]] = {"postgresql": {}}

_repos_initialized = False
_init_lock = threading.Lock()


def register_repo(backend: str, entity_type: str, repo: EntityRepository) -> None:
    if backend not in _repo_registry:
        raise ValueError(f"Unknown backend {backend!r}")
    _repo_registry[backend][entity_type] = repo


def _init_postgresql_repos() -> None:
    global _repos_initialized
    with _init_lock:
        if _repos_initialized:
            return
        from . import register_all

        register_all(_repo_registry["postgresql"])
        _repos_initialized = True


def get_repo(entity_type: str) -> EntityRepository:
    """Return the repository for the active backend (postgresql only)."""
    from ...handlers.config import Config

    backend = Config.DB_BACKEND
    if backend != "postgresql":
        raise ValueError(
            f"Unsupported DB_BACKEND {backend!r}; this engine requires "
            "PostgreSQL (plan §3)."
        )
    repo = _repo_registry.get(backend, {}).get(entity_type)
    if repo is None:
        _init_postgresql_repos()
        repo = _repo_registry[backend].get(entity_type)
    if repo is None:
        raise KeyError(f"No repository registered for entity {entity_type!r}")
    return repo


def clear_registry() -> None:
    global _repos_initialized
    _repo_registry["postgresql"].clear()
    _repos_initialized = False


__all__ = ["ENTITY_TYPES", "get_repo", "register_repo", "clear_registry"]
