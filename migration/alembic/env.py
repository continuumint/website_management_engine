# -*- coding: utf-8 -*-
"""Alembic migration environment for the Website Management Engine."""
from __future__ import print_function

import logging
import os
from logging.config import fileConfig

from alembic import context

from website_management_engine.handlers.config import Config
from website_management_engine.models.postgresql.base import Base
from website_management_engine.models.postgresql import (  # noqa: F401,E402
    AssistantConfigVersionModel,
    AssistantSessionModel,
    LeadHandoffModel,
    MarketingConnectionModel,
    MonitoringEventModel,
    OperationAttemptModel,
    OutboxEventModel,
    SiteModel,
    StateTransitionModel,
    TenantModel,
)

# Apply the table prefix so migrations create prefixed tables. The
# engine's fixed prefix is the default; WME_TABLE_PREFIX overrides.
_wme_table_prefix = os.environ.get("WME_TABLE_PREFIX", "") or Config.WME_TABLE_PREFIX
Base.table_prefix = _wme_table_prefix

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
logger = logging.getLogger("alembic.env")

_VERSION_TABLE = os.environ.get("WME_ALEMBIC_VERSION_TABLE", "wme_alembic_version")


def get_url():
    import os

    db_url = os.environ.get("DATABASE_URL")
    if db_url:
        return db_url
    try:
        if Config._initialized and Config.DB_BACKEND == "postgresql":
            setting = Config.get_setting()
            if setting.get("database_url"):
                return setting["database_url"]
            from urllib.parse import quote_plus

            return (
                f"postgresql+psycopg2://{setting['db_user']}:"
                f"{quote_plus(str(setting['db_password']))}"
                f"@{setting['db_host']}:{setting['db_port']}/{setting['db_schema']}"
            )
    except Exception:
        pass
    return config.get_main_option("sqlalchemy.url")


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        version_table=_VERSION_TABLE,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from sqlalchemy import create_engine

    connectable = create_engine(get_url(), pool_pre_ping=True)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            version_table=_VERSION_TABLE,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
