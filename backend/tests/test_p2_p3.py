"""
P2 & P3 Feature, Performance, Outbox, Timezone & Invitation Test Suite.
Runs against an isolated Alembic-migrated SQLite database.
Uses controlled mocks for outbound SendGrid/Twilio calls (no real provider keys needed).
"""
from datetime import date, datetime, timedelta
import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import AsyncMock, patch
import uuid

from cryptography.fernet import Fernet
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
_TEST_DB_URL = f"sqlite+aiosqlite:///{_tmp_db.name}"

os.environ.setdefault("DATABASE_URL", _TEST_DB_URL)
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("SECRET_KEY", "p2p3-test-secret-key-plenty-long-for-hs256-signing")

from app.core.config import settings  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.core.timezone_utils import (  # noqa: E402
    local_to_utc_naive,
    utc_to_local,
    workspace_day_bounds_utc,
)
from app.main import app  # noqa: E402
from app.models.models import (  # noqa: E402
    AutomationLog,
    Message,
    MessageChannel,
    MessageDirection,
    OutboxEvent,
    StaffInvitation,
)
from app.services.outbox_service import (  # noqa: E402
    dispatch_pending_outbox,
    enqueue_outbox_event,
    process_outbox_event,
)

_test_engine = create_async_engine(
    _TEST_DB_URL,
    connect_args={"check_same_thread": False, "timeout": 10},
)


@event.listens_for(_test_engine.sync_engine, "connect")
def _enable_fks(dbapi_connection, _connection_record):
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


_TestSessionLocal = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)


async def _override_get_db():
    async with _TestSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@pytest_asyncio.fixture(scope="module")
async def client():
    env = os.environ.copy()
    env["DATABASE_URL"] = _TEST_DB_URL
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=os.path.dirname(os.path.dirname(__file__)),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Alembic upgrade failed: {res.stderr}"
    rate_limiter.reset()
    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.pop(get_db, None)
    await _test_engine.dispose()
    try:
        os.unlink(_tmp_db.name)
    except OSError:
        pass


def test_timezone_dst_transitions():
    # US Spring forward 2026-03-08 (23-hour local day)
    s_start, s_end = workspace_day_bounds_utc(date(2026, 3, 8), "America/New_York")
    assert (s_end - s_start) == timedelta(hours=23)

    # US Fall back 2026-11-01 (25-hour local day)
    f_start, f_end = workspace_day_bounds_utc(date(2026, 11, 1), "America/New_York")
    assert (f_end - f_start) == timedelta(hours=25)

    # Round trip in IST (UTC+05:30)
    local_wall = datetime(2026, 7, 15, 14, 30)
    utc_val = local_to_utc_naive(local_wall, "Asia/Kolkata")
    assert utc_val == datetime(2026, 7, 15, 9, 0)
    back = utc_to_local(utc_val, "Asia/Kolkata")
    assert back.hour == 14 and back.minute == 30


@pytest.mark.asyncio
async def test_p2_outbox_retries_idempotency_and_pagination(client: AsyncClient):
    r = await client.post("/api/v1/auth/signup", json={
        "email": "p2-owner@example.com",
        "password": "Password123!",
        "full_name": "P2 Owner",
        "business_name": "P2 Studio",
    })
    assert r.status_code == 201
    hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = uuid.UUID(r.json()["workspace"]["id"])
    assert (await client.post("/api/v1/workspace/activate", headers=hdr)).status_code == 200

    # Create 5 contacts to verify server-side pagination
    contact_ids = []
    for i in range(5):
        cr = await client.post("/api/v1/contacts", headers=hdr, json={
            "name": f"Paginated User {i}",
            "email": f"page{i}@example.com",
        })
        assert cr.status_code == 201
        contact_ids.append(cr.json()["id"])

    p1 = (await client.get("/api/v1/contacts?page=1&page_size=2", headers=hdr)).json()
    assert len(p1["contacts"]) == 2
    assert p1["pagination"]["total"] == 5
    assert p1["pagination"]["total_pages"] == 3
    assert p1["pagination"]["has_next"] is True
    assert p1["pagination"]["has_prev"] is False

    # Inbox windowed conversations (no N+1) + pagination
    for cid in contact_ids[:3]:
        await client.post("/api/v1/inbox/messages", headers=hdr, json={
            "contact_id": cid, "direction": "inbound", "channel": "email", "content": "Hello!"
        })
    conv_res = (await client.get("/api/v1/inbox/conversations?page=1&page_size=2", headers=hdr)).json()
    assert len(conv_res["conversations"]) == 2
    # All 5 contacts have welcome automation messages logged, so 5 conversations exist
    assert conv_res["pagination"]["total"] == 5

    # Dashboard SQL aggregations & activities pagination
    dash = (await client.get("/api/v1/dashboard", headers=hdr)).json()
    assert dash["contacts"]["total"] == 5
    assert dash["contacts"]["unread_messages"] == 3
    acts = (await client.get("/api/v1/dashboard/activities?page=1&page_size=3", headers=hdr)).json()
    assert len(acts["activities"]) == 3
    assert acts["pagination"]["has_next"] is True

    # Transactional outbox idempotency + retry backoff + success using mocked SendGrid
    async with _TestSessionLocal() as db:
        msg = Message(
            workspace_id=ws_id,
            contact_id=uuid.UUID(contact_ids[0]),
            direction=MessageDirection.automated,
            channel=MessageChannel.email,
            content="Test outbox",
            delivery_status="queued",
            is_automated=True,
            is_read=True,
        )
        db.add(msg)
        await db.flush()
        e1 = await enqueue_outbox_event(
            db, ws_id, "send_email", "idem-key-1",
            {"to": "page0@example.com", "subject": "Hi", "body": "Body", "message_id": str(msg.id)},
            max_attempts=2,
        )
        # Duplicate idempotency key must be ignored
        e_dup = await enqueue_outbox_event(
            db, ws_id, "send_email", "idem-key-1",
            {"to": "page0@example.com", "subject": "Hi", "body": "Body"},
        )
        assert e1 is not None and e_dup is None
        evt_id = e1.id
        msg_id = msg.id
        await db.commit()

    # First attempt fails -> status stays pending with backoff next_retry_at
    with patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_email:
        mock_email.return_value = {"sent": False, "status": "failed", "detail": "HTTP 502"}
        r_fail = await process_outbox_event(evt_id, session_factory=_TestSessionLocal)
        assert r_fail["status"] == "pending"

    # Second attempt succeeds -> status completed & message delivery_status updated to 'sent'
    with patch("app.services.outbox_service.send_email", new_callable=AsyncMock) as mock_email:
        mock_email.return_value = {"sent": True, "status": "sent", "detail": "Email sent"}
        r_ok = await process_outbox_event(evt_id, session_factory=_TestSessionLocal)
        assert r_ok["status"] == "completed"

    async with _TestSessionLocal() as db:
        m_after = await db.scalar(select(Message).where(Message.id == msg_id))
        assert m_after.delivery_status == "sent"

    # Outbox list API
    outbox_res = (await client.get("/api/v1/automation/outbox", headers=hdr)).json()
    assert outbox_res["pagination"]["total"] == 1


@pytest.mark.asyncio
async def test_p3_triggers_public_forms_invites_and_integrations(client: AsyncClient):
    r = await client.post("/api/v1/auth/signup", json={
        "email": "p3-owner@example.com",
        "password": "Password123!",
        "full_name": "P3 Owner",
        "business_name": "P3 Care",
    })
    assert r.status_code == 201
    hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    slug = r.json()["workspace"]["slug"]
    assert (await client.post("/api/v1/workspace/activate", headers=hdr)).status_code == 200

    # Honest integration catalog: Google Calendar & AWS S3 clearly marked unsupported
    ig_list = (await client.get("/api/v1/workspace/integrations", headers=hdr)).json()["integrations"]
    by_type = {x["type"]: x for x in ig_list}
    assert by_type["calendar"]["supported"] is False
    assert by_type["storage"]["supported"] is False
    assert by_type["email"]["supported"] is True

    # Booking confirmed & cancelled automation triggers fire and log
    svc_id = (await client.post("/api/v1/workspace/services", headers=hdr, json={
        "name": "Checkup", "duration_min": 60, "price": 80.0
    })).json()["id"]
    c_id = (await client.post("/api/v1/contacts", headers=hdr, json={
        "name": "Trigger Client", "email": "trig@example.com"
    })).json()["id"]
    d = datetime.now() + timedelta(days=5)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    bk_id = (await client.post("/api/v1/bookings", headers=hdr, json={
        "service_id": svc_id, "contact_id": c_id, "scheduled_at": f"{d.strftime('%Y-%m-%d')}T11:00:00"
    })).json()["id"]
    assert (await client.patch(f"/api/v1/bookings/{bk_id}/status", headers=hdr, json={"status": "confirmed"})).status_code == 200
    assert (await client.patch(f"/api/v1/bookings/{bk_id}/status", headers=hdr, json={"status": "cancelled"})).status_code == 200
    logs = (await client.get("/api/v1/automation/logs?page_size=50", headers=hdr)).json()["logs"]
    triggers_logged = {lg["trigger"] for lg in logs}
    assert "booking_confirmed" in triggers_logged
    assert "booking_cancelled" in triggers_logged

    # Custom form with typed fields + public submission validation
    form_id = (await client.post("/api/v1/forms", headers=hdr, json={
        "name": "Health Intake",
        "description": "Pre-visit questionnaire",
        "form_type": "intake",
        "send_on_booking": False,
        "fields": [
            {"key": "age", "label": "Age", "type": "number", "required": True},
            {"key": "consent", "label": "I consent", "type": "checkbox", "required": True},
        ],
    })).json()["id"]

    pub_form = await client.get(f"/api/v1/public/forms/{slug}/{form_id}")
    assert pub_form.status_code == 200
    assert len(pub_form.json()["form"]["fields"]) == 2

    # Missing required field -> 422
    bad_sub = await client.post(f"/api/v1/public/forms/{slug}/{form_id}/submit", json={
        "name": "Form Guest", "email": "fguest@example.com", "data": {"age": 30}
    })
    assert bad_sub.status_code == 422

    # Valid submission -> 201
    ok_sub = await client.post(f"/api/v1/public/forms/{slug}/{form_id}/submit", json={
        "name": "Form Guest", "email": "fguest@example.com", "data": {"age": 30, "consent": True}
    })
    assert ok_sub.status_code == 201

    # Deactivating form blocks new public submissions while preserving historical submission
    assert (await client.delete(f"/api/v1/forms/{form_id}", headers=hdr)).status_code == 200
    assert (await client.post(f"/api/v1/public/forms/{slug}/{form_id}/submit", json={
        "name": "Late Guest", "email": "late@example.com", "data": {"age": 25, "consent": True}
    })).status_code == 404
    assert (await client.get("/api/v1/forms/submissions", headers=hdr)).json()["total"] == 1

    # Staff invitation flow: create -> verify hashed in DB -> lookup -> accept -> reuse fails
    st_id = (await client.post("/api/v1/workspace/staff", headers=hdr, json={
        "name": "Invitee Staff", "email": "invitee@example.com", "title": "Coordinator"
    })).json()["id"]
    inv_res = await client.post(f"/api/v1/workspace/staff/{st_id}/invite?role=staff", headers=hdr)
    assert inv_res.status_code == 201
    raw_token = inv_res.json()["dev_invite_path"].split("/")[-1]

    # Verify DB stores SHA-256 hash, NOT raw token
    conn = sqlite3.connect(_tmp_db.name)
    stored_hash = conn.execute(
        "SELECT token_hash FROM staff_invitations WHERE email = ?", ("invitee@example.com",)
    ).fetchone()[0]
    conn.close()
    assert stored_hash != raw_token
    assert stored_hash == hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    meta = await client.get(f"/api/v1/public/invitations/{raw_token}")
    assert meta.status_code == 200
    assert meta.json()["email"] == "invitee@example.com"

    acc = await client.post(f"/api/v1/public/invitations/{raw_token}/accept", json={
        "password": "StaffJoinPassword123!"
    })
    assert acc.status_code == 201
    staff_hdr = {"Authorization": f"Bearer {acc.json()['access_token']}"}
    assert (await client.get("/api/v1/dashboard", headers=staff_hdr)).status_code == 200
    # Staff cannot access owner-only integrations
    assert (await client.get("/api/v1/workspace/integrations", headers=staff_hdr)).status_code == 403
    # Reusing accepted invitation token fails
    assert (await client.post(f"/api/v1/public/invitations/{raw_token}/accept", json={
        "password": "AnotherPassword123!"
    })).status_code == 400
