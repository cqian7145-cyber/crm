"""Alembic migration environment reading DATABASE_URL from environment/.env."""

from __future__ import annotations

import os
from logging.config import fileConfig

import b2b_core.models  # noqa: F401 - register all ORM models on Base.metadata
from alembic import context
from b2b_core.buyer_schema_v1 import tables
from b2b_core.buyer_search_schema import search_table
from b2b_core.catalog_schema import catalog_tables
from b2b_core.config import get_settings
from b2b_core.database import Base
from b2b_core.phase0_schema import tables as phase0_tables
from b2b_core.studio_schema import studio_tables
from sqlalchemy import engine_from_config, pool

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

if "buyer_account" not in Base.metadata.tables:
    tables(Base.metadata)

if "acquisition_jobs" not in Base.metadata.tables:
    phase0_tables(Base.metadata)
if "buyer_search" not in Base.metadata.tables:
    search_table(Base.metadata)
if "studio_workspace" not in Base.metadata.tables:
    studio_tables(Base.metadata)
if "studio_product" not in Base.metadata.tables:
    catalog_tables(Base.metadata)
target_metadata = Base.metadata


def get_database_url() -> str:
    return os.getenv("DATABASE_URL") or get_settings().database_url


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_database_url()

    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
