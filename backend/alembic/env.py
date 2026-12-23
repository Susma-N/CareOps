import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings
from app.core.database import Base, build_engine_config
from app.models import models  # noqa: F401 — ensure all models registered

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Do NOT call config.set_main_option("sqlalchemy.url", ...) — ConfigParser rejects
# URL-encoded '%' characters in database passwords with InterpolationSyntaxError.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    clean_url, _ = build_engine_config(settings.DATABASE_URL, use_null_pool=True)
    context.configure(
        url=clean_url.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=clean_url.get_backend_name() == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    clean_url, eng_kwargs = build_engine_config(settings.DATABASE_URL, use_null_pool=True)
    connectable = create_async_engine(clean_url, **eng_kwargs)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
