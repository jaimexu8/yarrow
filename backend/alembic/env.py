import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from yarrow_db.config import db_settings
from yarrow_db.models import Base

from alembic import context

config = context.config
# The database URL is deliberately not stored with config.set_main_option:
# that goes through configparser interpolation, which raises on a password
# containing "%" and prints the whole URL, password included (NFR-23). The
# URL object from the settings goes straight to the engine instead.

if config.config_file_name is not None:
    # disable_existing_loggers=False: the default silences every logger
    # created before migrations run. The test suite migrates in-process, so
    # that silenced all app logging during tests.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=db_settings.async_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(db_settings.async_url, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
