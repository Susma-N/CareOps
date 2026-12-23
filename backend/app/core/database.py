# app/core/database.py
import logging
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import settings

logger = logging.getLogger(__name__)


def _parse_ssl_flag(value: str) -> Any:
    v = (value or "").strip().lower()
    if v in ("disable", "false", "0", "no"):
        return False
    if v in ("require", "verify-ca", "verify-full", "prefer", "allow", "true", "1", "yes"):
        return "require"
    return value


def build_engine_config(database_url: str, *, use_null_pool: bool = False) -> tuple[URL, dict[str, Any]]:
    """
    Build a SQLAlchemy URL object and async engine kwargs safely for SQLite and PostgreSQL/asyncpg.
    - Avoids ConfigParser %-interpolation issues on URL-encoded passwords.
    - Translates libpq-style `sslmode` query params into asyncpg `connect_args["ssl"]`.
    - Disables asyncpg statement caches when connecting through transaction poolers (port 6543
      or `?pgbouncer=true`).
    - Keeps SQLite dev settings unchanged.
    """
    url = make_url(database_url)
    backend = url.get_backend_name()

    if backend == "sqlite":
        kwargs: dict[str, Any] = {
            "echo": False,
            "pool_pre_ping": True,
            "connect_args": {"check_same_thread": False, "timeout": 10},
        }
        if use_null_pool:
            kwargs["poolclass"] = NullPool
        return url, kwargs

    query = dict(url.query)
    connect_args: dict[str, Any] = {}

    if "sslmode" in query:
        raw_sslmode = query.pop("sslmode")
        if isinstance(raw_sslmode, (list, tuple)):
            raw_sslmode = raw_sslmode[0]
        connect_args["ssl"] = _parse_ssl_flag(str(raw_sslmode))
    if "ssl" in query:
        raw_ssl = query.pop("ssl")
        if isinstance(raw_ssl, (list, tuple)):
            raw_ssl = raw_ssl[0]
        connect_args["ssl"] = _parse_ssl_flag(str(raw_ssl))

    pgbouncer_param = query.pop("pgbouncer", None)
    if isinstance(pgbouncer_param, (list, tuple)):
        pgbouncer_param = pgbouncer_param[0]
    is_pgbouncer = (
        url.port == 6543
        or (pgbouncer_param is not None and str(pgbouncer_param).strip().lower() in ("true", "1", "yes"))
    )
    if backend == "postgresql" and is_pgbouncer:
        connect_args["statement_cache_size"] = 0
        connect_args["prepared_statement_cache_size"] = 0

    clean_url = url.set(query=query)
    kwargs = {"echo": False, "pool_pre_ping": True}
    if connect_args:
        kwargs["connect_args"] = connect_args
    if use_null_pool:
        kwargs["poolclass"] = NullPool
    else:
        # Small connection pool suitable for single-worker free-tier hosting (e.g. Render Free + Supabase Pooler)
        kwargs.update({
            "pool_size": 5,
            "max_overflow": 5,
            "pool_timeout": 30,
            "pool_recycle": 300,
        })
    return clean_url, kwargs


def attach_sqlite_listeners(async_engine) -> None:
    """Enable SQLite FKs, busy timeout, and explicit BEGIN transactions so SAVEPOINTs roll back cleanly."""
    @event.listens_for(async_engine.sync_engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record):
        # Disable pysqlite implicit autocommit around SAVEPOINT / DDL so outer ROLLBACK works faithfully.
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    @event.listens_for(async_engine.sync_engine, "begin")
    def _do_begin(conn):
        conn.exec_driver_sql("BEGIN")


_engine_url, engine_kwargs = build_engine_config(settings.DATABASE_URL)
engine = create_async_engine(_engine_url, **engine_kwargs)

if settings.is_sqlite:
    attach_sqlite_listeners(engine)

AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def create_tables():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            pending_outbox_ids = list(session.info.pop("_pending_outbox_ids", ()))
            await session.commit()
        except Exception:
            session.info.pop("_pending_outbox_ids", None)
            await session.rollback()
            raise
        finally:
            await session.close()

        # Best-effort inline dispatch ONLY after successful commit when Redis/Celery is unconfigured.
        if pending_outbox_ids and not (settings.REDIS_URL or "").strip():
            from app.services.outbox_service import schedule_inline_outbox_dispatch
            schedule_inline_outbox_dispatch(pending_outbox_ids, session_factory=AsyncSessionLocal)
