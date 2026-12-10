# -*- coding: utf-8 -*-
"""Central configuration singleton for the Website Management Engine.

Mirrors the supplier engine's ``Config`` shape, minus the AWS/DynamoDB
surface this engine does not have. PostgreSQL is the only supported
backend (plan §3: "reject unsupported backends rather than silently
falling back to a different store").
"""
from __future__ import print_function

__author__ = "bibow"

import logging
import threading
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import scoped_session, sessionmaker



class Config:
    """Centralized configuration class for the ``wme`` service."""

    _initialized: bool = False
    _init_lock = threading.Lock()
    _logger: Optional[logging.Logger] = None
    _setting: Dict[str, Any] = {}

    # Backend selection: ``postgresql`` only (plan §3).
    DB_BACKEND: str = "postgresql"
    SUPPORTED_BACKENDS: tuple = ("postgresql",)

    # Fixed table prefix (S0-1 contract, plan §3).
    WME_TABLE_PREFIX: str = "wme_"

    # PostgreSQL session; initialized from the ``db_*`` settings.
    db_session = None

    # S0-3 principal policy: both default ON for this engine. Actor
    # identity always comes from the gateway-injected principal; no
    # mutation accepts client-supplied actor or partition (plan §5).
    ACTORS_FROM_PRINCIPAL: bool = True
    ENFORCE_ROLES: bool = True

    # Resolved by the gateway from secret references (plan §4: store
    # secret references rather than secrets). Injectable for tests.
    SECRET_RESOLVER: Optional[Callable[[str], bytes]] = None

    @classmethod
    def initialize(cls, logger: logging.Logger, setting: Dict[str, Any]) -> None:
        """Configure the singleton from gateway settings.

        Idempotent: the gateway constructs the engine per request, so the
        DB engine/session and table prefix are created once per process.
        """
        with cls._init_lock:
            cls._logger = logger
            cls._setting = dict(setting or {})

            backend = str(
                cls._setting.get("db_backend", cls.DB_BACKEND)
            ).strip().lower() or cls.DB_BACKEND
            if backend not in cls.SUPPORTED_BACKENDS:
                raise ValueError(
                    f"Unsupported DB_BACKEND {backend!r}; the Website "
                    "Management Engine requires PostgreSQL (plan §3)."
                )
            cls.DB_BACKEND = backend

            prefix = str(
                cls._setting.get("wme_table_prefix", cls.WME_TABLE_PREFIX)
            )
            cls.WME_TABLE_PREFIX = prefix

            cls._set_table_prefix(prefix)
            if cls.db_session is None:
                cls._initialize_db_session()

            cls._initialized = True

    @classmethod
    def _set_table_prefix(cls, prefix: str) -> None:
        from ..models.postgresql.base import Base

        Base.table_prefix = prefix

    @classmethod
    def _initialize_db_session(cls) -> None:
        setting = cls._setting
        from urllib.parse import quote_plus

        from sqlalchemy import create_engine

        url = setting.get("database_url") or (
            "postgresql+psycopg2://{user}:{password}@{host}:{port}/{schema}".format(
                user=setting.get("db_user", "postgres"),
                password=quote_plus(str(setting.get("db_password", ""))),
                host=setting.get("db_host", "127.0.0.1"),
                port=setting.get("db_port", 5432),
                schema=setting.get("db_schema", "wme"),
            )
        )
        engine = create_engine(url, pool_pre_ping=True)
        cls.db_session = scoped_session(
            sessionmaker(bind=engine, expire_on_commit=False)
        )

    @classmethod
    def get_setting(cls) -> Dict[str, Any]:
        if not cls._initialized:
            raise ValueError("Config must be initialized first")
        return cls._setting

    @classmethod
    def get_logger(cls) -> logging.Logger:
        return cls._logger or logging.getLogger()

    @classmethod
    def _set_rls_context(cls, partition_key: str) -> None:
        """Set the RLS tenant context on the shared PostgreSQL session."""
        if cls.db_session is None:
            return
        from ..utils.rls import set_rls_context

        set_rls_context(cls.db_session, partition_key)

    @classmethod
    def reset(cls) -> None:
        """Test helper: drop DB/session state without dropping settings."""
        cls._initialized = False
        cls.db_session = None
