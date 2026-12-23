"""
Stage 2 deployment-readiness tests:
- Alembic offline migration handling for URL-encoded '%' passwords (no ConfigParser error)
- build_engine_config for SQLite, PostgreSQL Session Pooler (:5432), Transaction Pooler (:6543), SSL
- Safe post-commit inline outbox dispatch fallback (commit-first, rollback-safe, non-blocking,
  idempotent, Redis-gated, retry/backoff, concurrent duplicate prevention)
"""
from datetime import timedelta
import asyncio
import logging
import os
import subprocess
import sys
import tempfile
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import database as db_mod
from app.core.config import settings
from app.core.database import attach_sqlite_listeners, build_engine_config
from app.core.timezone_utils import utc_now_naive
from app.models.models import OutboxEvent, User, UserRole, Workspace
from app.services.outbox_service import (
    STALE_PROCESSING_TIMEOUT_SECONDS,
    dispatch_pending_outbox,
    enqueue_outbox_event,
    process_outbox_event,
    reclaim_stale_processing_events,
    schedule_inline_outbox_dispatch,
)


def test_build_engine_config_sqlite_unchanged():
    url, kwargs = build_engine_config("sqlite+aiosqlite:///./dev.db")
    assert url.get_backend_name() == "sqlite"
    assert kwargs["pool_pre_ping"] is True
    assert kwargs["connect_args"] == {"check_same_thread": False, "timeout": 10}
    assert "pool_size" not in kwargs


def test_build_engine_config_pg_session_pooler_and_ssl():
    # Synthetic placeholder URL with URL-encoded '%', '@', '/' characters
    sample_url = "postgresql+asyncpg://user_pool:p%40ss%25w%2Frd@pooler.invalid:5432/appdb?sslmode=require"
    url, kwargs = build_engine_config(sample_url)
    assert url.get_backend_name() == "postgresql"
    assert url.password == "p@ss%w/rd"
    assert url.port == 5432
    assert "sslmode" not in url.query
    assert kwargs["connect_args"]["ssl"] == "require"
    assert "statement_cache_size" not in kwargs["connect_args"]
    assert kwargs["pool_size"] == 5
    assert kwargs["max_overflow"] == 5
    assert kwargs["pool_recycle"] == 300
    assert kwargs["pool_pre_ping"] is True


def test_build_engine_config_pg_transaction_pooler_disables_caches():
    sample_url = "postgresql+asyncpg://user_tx:s%25cret@pooler.invalid:6543/appdb?ssl=require"
    url, kwargs = build_engine_config(sample_url)
    assert url.port == 6543
    assert "ssl" not in url.query
    assert kwargs["connect_args"]["ssl"] == "require"
    assert kwargs["connect_args"]["statement_cache_size"] == 0
    assert kwargs["connect_args"]["prepared_statement_cache_size"] == 0

    # Explicit ?pgbouncer=true also disables statement caches on non-6543 ports
    _, kwargs_pgb = build_engine_config(
        "postgresql+asyncpg://user_tx:s%25cret@pooler.invalid:5432/appdb?sslmode=require&pgbouncer=true"
    )
    assert kwargs_pgb["connect_args"]["statement_cache_size"] == 0
    assert kwargs_pgb["connect_args"]["prepared_statement_cache_size"] == 0

    # NullPool option for Alembic/Celery
    _, kwargs_null = build_engine_config(sample_url, use_null_pool=True)
    assert "poolclass" in kwargs_null
    assert "pool_size" not in kwargs_null


def test_alembic_offline_accepts_percent_encoded_pg_password():
    env = os.environ.copy()
    env["DATABASE_URL"] = "postgresql+asyncpg://ci_user:p%40ss%25w%2Frd@pooler.invalid:6543/appdb?sslmode=require"
    env["ENVIRONMENT"] = "development"
    backend_dir = os.path.dirname(os.path.dirname(__file__))
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Alembic offline SQL generation failed: {res.stderr[:300]}"
    assert "CREATE TABLE outbox_events" in res.stdout
    assert "p%40ss" not in res.stdout


@pytest.mark.asyncio
async def test_inline_outbox_dispatch_lifecycle_and_safety():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_url = f"sqlite+aiosqlite:///{tmp.name}"
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["ENVIRONMENT"] = "development"
    env["SECRET_KEY"] = "inline-outbox-test-secret-key-at-least-32-chars"
    backend_dir = os.path.dirname(os.path.dirname(__file__))
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr

    eng = create_async_engine(db_url, connect_args={"check_same_thread": False, "timeout": 10})
    attach_sqlite_listeners(eng)

    SF = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    async with SF() as db:
        u = User(email="inline@example.com", hashed_pw="x", full_name="Inline", role=UserRole.owner)
        db.add(u)
        await db.flush()
        w = Workspace(owner_id=u.id, name="Inline WS", slug=f"inline-{uuid.uuid4().hex[:6]}")
        db.add(w)
        await db.flush()
        ws_id = w.id
        await db.commit()

    try:
        # 1. Non-blocking dispatch & commit-before-dispatch via get_db() when REDIS_URL is empty
        dispatched_seen_in_db = []
        send_started = asyncio.Event()
        release_send = asyncio.Event()

        async def slow_send(*args, **kwargs):
            send_started.set()
            await release_send.wait()
            return {"sent": True, "status": "sent", "detail": "mocked ok"}

        with (
            patch.object(db_mod, "AsyncSessionLocal", SF),
            patch.object(settings, "REDIS_URL", ""),
            patch("app.services.outbox_service.send_email", side_effect=slow_send) as mock_send,
        ):
            gen = db_mod.get_db()
            session = await gen.__anext__()
            ev = await enqueue_outbox_event(
                session,
                ws_id,
                "send_email",
                f"inline-ok-{uuid.uuid4().hex[:6]}",
                {"to": "client@example.com", "subject": "Hi", "body": "Body"},
            )
            ev_id = ev.id
            # Duplicate idempotency key does not queue twice
            dup = await enqueue_outbox_event(
                session,
                ws_id,
                "send_email",
                ev.idempotency_key,
                {"to": "client@example.com", "subject": "Hi", "body": "Body"},
            )
            assert dup is None
            assert session.info.get("_pending_outbox_ids") == [ev_id]

            # Finishing get_db commits & schedules task WITHOUT blocking on release_send
            with pytest.raises(StopAsyncIteration):
                await gen.__anext__()

            await asyncio.wait_for(send_started.wait(), timeout=2.0)
            # While send is still in flight, event is committed & claimed as processing in DB
            async with SF() as check_db:
                row = await check_db.scalar(select(OutboxEvent).where(OutboxEvent.id == ev_id))
                dispatched_seen_in_db.append(row.status)
                assert row.status == "processing"

            release_send.set()
            # Wait briefly for background task completion
            for _ in range(40):
                async with SF() as check_db:
                    row = await check_db.scalar(select(OutboxEvent).where(OutboxEvent.id == ev_id))
                    if row.status == "completed":
                        break
                await asyncio.sleep(0.05)
            assert row.status == "completed"
            assert mock_send.await_count == 1

        # 2. Rollback does NOT dispatch inline
        with (
            patch.object(db_mod, "AsyncSessionLocal", SF),
            patch.object(settings, "REDIS_URL", ""),
            patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_send_rb,
        ):
            gen = db_mod.get_db()
            session = await gen.__anext__()
            ev_rb = await enqueue_outbox_event(
                session,
                ws_id,
                "send_email",
                f"inline-rb-{uuid.uuid4().hex[:6]}",
                {"to": "client@example.com", "subject": "Hi", "body": "Body"},
            )
            ev_rb_id = ev_rb.id
            with pytest.raises(RuntimeError, match="boom"):
                await gen.athrow(RuntimeError("boom"))
            await asyncio.sleep(0.05)
            assert mock_send_rb.await_count == 0
            async with SF() as check_db:
                assert await check_db.scalar(select(OutboxEvent).where(OutboxEvent.id == ev_rb_id)) is None

        # 3. When REDIS_URL is set, get_db() does NOT dispatch inline
        with (
            patch.object(db_mod, "AsyncSessionLocal", SF),
            patch.object(settings, "REDIS_URL", "redis://localhost:6379/0"),
            patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_send_redis,
        ):
            gen = db_mod.get_db()
            session = await gen.__anext__()
            ev_rd = await enqueue_outbox_event(
                session,
                ws_id,
                "send_email",
                f"inline-redis-{uuid.uuid4().hex[:6]}",
                {"to": "client@example.com", "subject": "Hi", "body": "Body"},
            )
            ev_rd_id = ev_rd.id
            with pytest.raises(StopAsyncIteration):
                await gen.__anext__()
            await asyncio.sleep(0.05)
            assert mock_send_redis.await_count == 0
            async with SF() as check_db:
                row = await check_db.scalar(select(OutboxEvent).where(OutboxEvent.id == ev_rd_id))
                assert row.status == "pending"

        # 4. Provider failure leaves event pending with backoff; concurrent dispatch sends once
        with patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_fail:
            mock_fail.return_value = {"sent": False, "status": "failed", "detail": "HTTP 503"}
            out = await process_outbox_event(ev_rd_id, session_factory=SF)
            assert out["status"] == "pending"
            async with SF() as check_db:
                row = await check_db.scalar(select(OutboxEvent).where(OutboxEvent.id == ev_rd_id))
                assert row.attempts == 1
                assert row.next_retry_at is not None

        calls = 0

        async def _once(*args, **kwargs):
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.05)
            return {"sent": True, "status": "sent", "detail": "ok"}

        with patch("app.services.outbox_service.send_email", side_effect=_once):
            t = schedule_inline_outbox_dispatch([ev_rd_id], session_factory=SF)
            r_manual = await process_outbox_event(ev_rd_id, session_factory=SF)
            assert t is not None
            await t
        assert calls == 1
        assert r_manual.get("status") == "completed" or r_manual.get("skipped") is True
    finally:
        await eng.dispose()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


@pytest.mark.asyncio
async def test_outbox_stale_recovery_and_unexpected_exception():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db_url = f"sqlite+aiosqlite:///{tmp.name}"
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["ENVIRONMENT"] = "development"
    env["SECRET_KEY"] = "stale-outbox-test-secret-key-at-least-32-chars"
    backend_dir = os.path.dirname(os.path.dirname(__file__))
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir,
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr

    eng = create_async_engine(db_url, connect_args={"check_same_thread": False, "timeout": 10})
    attach_sqlite_listeners(eng)
    SF = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    now = utc_now_naive()
    stale_time = now - timedelta(seconds=STALE_PROCESSING_TIMEOUT_SECONDS + 30)

    async with SF() as db:
        u = User(email="stale@example.com", hashed_pw="x", full_name="Stale", role=UserRole.owner)
        db.add(u)
        await db.flush()
        w = Workspace(owner_id=u.id, name="Stale WS", slug=f"stale-{uuid.uuid4().hex[:6]}")
        db.add(w)
        await db.flush()
        ws_id = w.id

        ev_live = OutboxEvent(
            workspace_id=ws_id, event_type="send_email", idempotency_key="live-1",
            payload={"to": "a@example.com", "subject": "S", "body": "B"},
            status="processing", attempts=1, max_attempts=3, updated_at=now,
        )
        ev_stale_retry = OutboxEvent(
            workspace_id=ws_id, event_type="send_email", idempotency_key="stale-retry-1",
            payload={"to": "b@example.com", "subject": "S", "body": "B"},
            status="processing", attempts=1, max_attempts=3, updated_at=stale_time,
        )
        ev_stale_exhausted = OutboxEvent(
            workspace_id=ws_id, event_type="send_email", idempotency_key="stale-dead-1",
            payload={"to": "c@example.com", "subject": "S", "body": "B"},
            status="processing", attempts=3, max_attempts=3, updated_at=stale_time,
        )
        ev_boom = OutboxEvent(
            workspace_id=ws_id, event_type="send_email", idempotency_key="boom-1",
            payload={"to": "d@example.com", "subject": "S", "body": "B"},
            status="pending", attempts=0, max_attempts=3, next_retry_at=now,
        )
        db.add_all([ev_live, ev_stale_retry, ev_stale_exhausted, ev_boom])
        await db.flush()
        live_id, stale_retry_id, stale_dead_id, boom_id = (
            ev_live.id, ev_stale_retry.id, ev_stale_exhausted.id, ev_boom.id
        )
        await db.commit()

    try:
        # 1. Live `processing` event is NOT stolen; stale retryable is requeued & completed;
        #    stale exhausted moves to `failed`.
        with patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_email:
            mock_email.return_value = {"sent": True, "status": "sent", "detail": "ok"}
            reclaimed = await reclaim_stale_processing_events(session_factory=SF)
            assert reclaimed == {"requeued": 1, "failed": 1}

            # Re-check: live event still processing; exhausted event failed
            async with SF() as db:
                assert (await db.scalar(select(OutboxEvent).where(OutboxEvent.id == live_id))).status == "processing"
                assert (await db.scalar(select(OutboxEvent).where(OutboxEvent.id == stale_dead_id))).status == "failed"

            # Direct dispatch skips live `processing` event and processes requeued event
            assert (await process_outbox_event(live_id, session_factory=SF)).get("skipped") is True
            assert (await process_outbox_event(stale_retry_id, session_factory=SF))["status"] == "completed"

        # 2. Unexpected exception in provider call never leaves event stuck in `processing`
        #    and never leaks exception message/credentials into logs or `last_error`.
        captured = []

        class _H(logging.Handler):
            def emit(self, record):
                captured.append(self.format(record))

        lh = _H()
        logging.getLogger("app.services.outbox_service").addHandler(lh)
        try:
            with patch("app.services.outbox_service.send_email", side_effect=RuntimeError("api_key=LEAK_ME_123")):
                out = await process_outbox_event(boom_id, session_factory=SF)
            assert out["status"] == "pending"
            assert "LEAK_ME_123" not in out["detail"]
            assert "LEAK_ME_123" not in "\n".join(captured)
            async with SF() as db:
                row = await db.scalar(select(OutboxEvent).where(OutboxEvent.id == boom_id))
                assert row.status == "pending"
                assert row.attempts == 1
                assert row.next_retry_at is not None
                assert "RuntimeError" in (row.last_error or "")
                assert "LEAK_ME_123" not in (row.last_error or "")
        finally:
            logging.getLogger("app.services.outbox_service").removeHandler(lh)

        # 3. dispatch_pending_outbox() also recovers stale rows directly in one call
        async with SF() as db:
            ev_stale2 = OutboxEvent(
                workspace_id=ws_id, event_type="send_email", idempotency_key="stale-dispatch-2",
                payload={"to": "e@example.com", "subject": "S", "body": "B"},
                status="processing", attempts=1, max_attempts=3, updated_at=stale_time,
            )
            db.add(ev_stale2)
            await db.flush()
            stale2_id = ev_stale2.id
            await db.commit()

        with patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_email2:
            mock_email2.return_value = {"sent": True, "status": "sent", "detail": "ok"}
            d_res = await dispatch_pending_outbox(session_factory=SF)
            assert d_res["reclaimed"]["requeued"] == 1
            async with SF() as db:
                assert (await db.scalar(select(OutboxEvent).where(OutboxEvent.id == stale2_id))).status == "completed"

        # 4. Stale worker fencing: a slow worker (attempts=1) finishing AFTER another worker
        #    reclaimed (attempts=2) and marked the event `pending`/`failed` MUST NOT overwrite it.
        async with SF() as db:
            ev_fence = OutboxEvent(
                workspace_id=ws_id, event_type="send_email", idempotency_key="fence-1",
                payload={"to": "f@example.com", "subject": "S", "body": "B"},
                status="pending", attempts=0, max_attempts=3, next_retry_at=now,
            )
            db.add(ev_fence)
            await db.flush()
            fence_id = ev_fence.id
            await db.commit()

        fence_entered = asyncio.Event()
        fence_release = asyncio.Event()

        async def _slow_first(*args, **kwargs):
            fence_entered.set()
            await fence_release.wait()
            return {"sent": False, "status": "failed", "detail": "stale attempt 1 error"}

        with patch("app.services.outbox_service.send_email", side_effect=_slow_first):
            t_stale = asyncio.create_task(
                process_outbox_event(fence_id, session_factory=SF, stale_after_seconds=0)
            )
            await asyncio.wait_for(fence_entered.wait(), timeout=2.0)
            # Simulate second worker reclaiming stale lease (attempts -> 2) and failing it to `pending`
            async with SF() as db:
                row = await db.scalar(select(OutboxEvent).where(OutboxEvent.id == fence_id))
                row.attempts = 2
                row.status = "pending"
                row.last_error = "newer attempt 2 state"
                await db.commit()
            fence_release.set()
            r_stale = await t_stale
        assert r_stale.get("skipped") is True
        async with SF() as db:
            row = await db.scalar(select(OutboxEvent).where(OutboxEvent.id == fence_id))
            assert row.attempts == 2
            assert row.status == "pending"
            assert row.last_error == "newer attempt 2 state"
    finally:
        await eng.dispose()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass
