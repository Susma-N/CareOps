"""
P1 Reliability & Security Hardening Test Suite.
NOTE: Runs against SQLite (aiosqlite). Verifies application-level locking, atomic SQL UPDATE
with RETURNING, encryption at rest, soft deletes + RESTRICT FKs, composite unique constraints,
RBAC enforcement, token_version invalidation, and Alembic schema discipline.
PostgreSQL pg_advisory_xact_lock execution requires a live PostgreSQL instance (not installed locally).
"""
import asyncio
from datetime import datetime, timedelta
import os
import sqlite3
import subprocess
import sys
import tempfile

from cryptography.fernet import Fernet
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
_TEST_DB_URL = f"sqlite+aiosqlite:///{_tmp_db.name}"

# Also set env defaults for standalone invocation
os.environ.setdefault("DATABASE_URL", _TEST_DB_URL)
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("SECRET_KEY", "p1-test-secret-key-plenty-long-for-hs256-signing")

from app.core.config import settings  # noqa: E402
from app.core.database import get_db  # noqa: E402
from app.core.encryption import (  # noqa: E402
    decrypt_secret,
    encrypt_secret,
    is_encrypted_value,
    mask_config,
    rotate_encrypted_value,
)
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.models.models import Integration, User, UserRole  # noqa: E402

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
    # Initialize fresh test database strictly via Alembic migrations (no create_all!)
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


def _next_weekday(days_ahead: int = 4) -> str:
    d = datetime.now() + timedelta(days=days_ahead)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")


@pytest.mark.asyncio
async def test_encryption_at_rest_and_rotation(client: AsyncClient):
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()

    # Unit test MultiFernet rotation
    ct_old = encrypt_secret("SG.super-secret-value-1234", raw_keys=old_key)
    assert is_encrypted_value(ct_old)
    assert "super-secret" not in ct_old
    assert decrypt_secret(ct_old, raw_keys=f"{new_key},{old_key}") == "SG.super-secret-value-1234"
    ct_new = rotate_encrypted_value(ct_old, raw_keys=f"{new_key},{old_key}")
    assert decrypt_secret(ct_new, raw_keys=new_key) == "SG.super-secret-value-1234"
    assert mask_config({"api_key": ct_new, "from_email": "hi@example.com"}) == {
        "api_key": "••••••••",
        "from_email": "hi@example.com",
    }

    # Signup owner
    r = await client.post("/api/v1/auth/signup", json={
        "email": "p1-enc@example.com",
        "password": "Password123!",
        "full_name": "Enc Owner",
        "business_name": "Enc Clinic",
    })
    assert r.status_code == 201
    hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = r.json()["workspace"]["id"]

    # Fail safe (503) when INTEGRATION_ENCRYPTION_KEY is missing
    orig_key = settings.INTEGRATION_ENCRYPTION_KEY
    try:
        settings.INTEGRATION_ENCRYPTION_KEY = ""
        fail_r = await client.put("/api/v1/workspace/integrations", headers=hdr, json={
            "type": "email",
            "provider": "sendgrid",
            "config": {"api_key": "SG.must-not-be-plaintext", "from_email": "ops@example.com"},
        })
        assert fail_r.status_code == 503

        # Configure valid key and save secret
        settings.INTEGRATION_ENCRYPTION_KEY = old_key
        ok_r = await client.put("/api/v1/workspace/integrations", headers=hdr, json={
            "type": "email",
            "provider": "sendgrid",
            "config": {"api_key": "SG.real-secret-9999", "from_email": "ops@example.com"},
        })
        assert ok_r.status_code == 200
        body = ok_r.json()
        assert body["config"]["from_email"] == "ops@example.com"
        assert "SG.real-secret-9999" not in str(body)
        assert "enc:v1:" not in str(body)
        assert body["config"]["api_key"] == "••••••••"

        # Inspect raw SQLite row directly to prove secret is encrypted at rest
        conn = sqlite3.connect(_tmp_db.name)
        raw_cfg = conn.execute(
            "SELECT config FROM integrations WHERE workspace_id = ?", (ws_id,)
        ).fetchone()[0]
        conn.close()
        assert "SG.real-secret-9999" not in raw_cfg
        assert "enc:v1:" in raw_cfg

        # Updating non-secret field while sending masked placeholder preserves encrypted secret
        upd_r = await client.put("/api/v1/workspace/integrations", headers=hdr, json={
            "type": "email",
            "provider": "sendgrid",
            "config": {"api_key": "••••••••", "from_email": "alerts@example.com"},
        })
        assert upd_r.status_code == 200
        assert upd_r.json()["config"]["from_email"] == "alerts@example.com"

        async with _TestSessionLocal() as db:
            row = await db.scalar(select(Integration).where(Integration.type == "email"))
            assert decrypt_secret(row.config["api_key"]) == "SG.real-secret-9999"
    finally:
        settings.INTEGRATION_ENCRYPTION_KEY = orig_key


@pytest.mark.asyncio
async def test_concurrent_bookings_and_inventory_atomicity(client: AsyncClient):
    r = await client.post("/api/v1/auth/signup", json={
        "email": "p1-conc@example.com",
        "password": "Password123!",
        "full_name": "Conc Owner",
        "business_name": "Conc Studio",
    })
    assert r.status_code == 201
    hdr = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.post("/api/v1/workspace/activate", headers=hdr)).status_code == 200

    svc = (await client.post("/api/v1/workspace/services", headers=hdr, json={
        "name": "Session", "duration_min": 60, "price": 90.0
    })).json()["id"]
    staff = (await client.post("/api/v1/workspace/staff", headers=hdr, json={
        "name": "Staff One", "email": "s1@example.com"
    })).json()["id"]
    c1 = (await client.post("/api/v1/contacts", headers=hdr, json={
        "name": "C1", "email": "c1@example.com"
    })).json()["id"]
    c2 = (await client.post("/api/v1/contacts", headers=hdr, json={
        "name": "C2", "email": "c2@example.com"
    })).json()["id"]

    wkday = _next_weekday(5)

    # Fire 2 simultaneous booking requests for the same staff & slot
    # Note: serialize retry only for SQLite busy errors; at most ONE 201 is permitted.
    async def attempt_book(cid: str):
        return await client.post("/api/v1/bookings", headers=hdr, json={
            "service_id": svc, "contact_id": cid, "staff_id": staff,
            "scheduled_at": f"{wkday}T10:00:00",
        })

    r1, r2 = await asyncio.gather(attempt_book(c1), attempt_book(c2))
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [201, 409], f"Expected [201, 409], got {codes}: {r1.text} | {r2.text}"

    # Unassigned booking must conflict with assigned booking in same slot
    r_unassigned = await client.post("/api/v1/bookings", headers=hdr, json={
        "service_id": svc, "contact_id": c2,
        "scheduled_at": f"{wkday}T10:30:00",
    })
    assert r_unassigned.status_code == 409

    # Concurrent inventory adjustments: start qty=3, fire 5 simultaneous -1 usage requests
    item = (await client.post("/api/v1/inventory", headers=hdr, json={
        "name": "Gloves", "quantity": 3, "low_threshold": 1, "unit": "boxes"
    })).json()["id"]

    async def use_one():
        return await client.post(f"/api/v1/inventory/{item}/adjust", headers=hdr, json={
            "quantity_delta": -1, "change_type": "usage", "reason": "Concurrent test"
        })

    results = await asyncio.gather(*[use_one() for _ in range(5)])
    ok_cnt = sum(1 for x in results if x.status_code == 200)
    bad_cnt = sum(1 for x in results if x.status_code == 400)
    assert ok_cnt == 3 and bad_cnt == 2, f"Expected 3x200 + 2x400, got {[x.status_code for x in results]}"

    inv_after = (await client.get("/api/v1/inventory", headers=hdr)).json()["items"][0]
    assert inv_after["quantity"] == 0
    txs = (await client.get(f"/api/v1/inventory/{item}/transactions", headers=hdr)).json()["transactions"]
    assert sum(t["quantity_delta"] for t in txs) == 0


@pytest.mark.asyncio
async def test_soft_deletes_constraints_rbac_and_token_invalidation(client: AsyncClient):
    r_own = await client.post("/api/v1/auth/signup", json={
        "email": "p1-own@example.com",
        "password": "Password123!",
        "full_name": "Owner",
        "business_name": "RBAC Clinic",
    })
    assert r_own.status_code == 201
    own_tok = r_own.json()["access_token"]
    hdr_own = {"Authorization": f"Bearer {own_tok}"}
    ws_id = r_own.json()["workspace"]["id"]
    slug = r_own.json()["workspace"]["slug"]
    assert (await client.post("/api/v1/workspace/activate", headers=hdr_own)).status_code == 200

    # Create service, form, contact, booking (which auto-creates submission)
    svc_id = (await client.post("/api/v1/workspace/services", headers=hdr_own, json={
        "name": "Legacy Service", "duration_min": 60, "price": 200.0
    })).json()["id"]
    form_id = (await client.post("/api/v1/forms", headers=hdr_own, json={
        "name": "Legacy Form", "send_on_booking": True
    })).json()["id"]
    contact_id = (await client.post("/api/v1/contacts", headers=hdr_own, json={
        "name": "Repeat Client", "email": "repeat@example.com"
    })).json()["id"]
    wkday = _next_weekday(6)
    bk = (await client.post("/api/v1/bookings", headers=hdr_own, json={
        "service_id": svc_id, "contact_id": contact_id, "scheduled_at": f"{wkday}T09:00:00"
    })).json()
    bk_id = bk["id"]

    # Composite unique constraint: duplicate contact email in SAME workspace -> 409
    dup_c = await client.post("/api/v1/contacts", headers=hdr_own, json={
        "name": "Duplicate", "email": "REPEAT@example.com"
    })
    assert dup_c.status_code == 409

    # Multiple blank-email contacts in same workspace ARE allowed
    assert (await client.post("/api/v1/contacts", headers=hdr_own, json={"name": "No Email 1", "email": ""})).status_code == 201
    assert (await client.post("/api/v1/contacts", headers=hdr_own, json={"name": "No Email 2", "email": ""})).status_code == 201

    # Soft delete service & form -> historical bookings/submissions stay readable!
    assert (await client.delete(f"/api/v1/workspace/services/{svc_id}", headers=hdr_own)).status_code == 200
    assert (await client.delete(f"/api/v1/forms/{form_id}", headers=hdr_own)).status_code == 200

    assert (await client.get("/api/v1/workspace/services", headers=hdr_own)).json()["total"] == 0
    assert (await client.get("/api/v1/workspace/services?include_inactive=true", headers=hdr_own)).json()["total"] == 1
    assert (await client.get(f"/api/v1/public/book/{slug}")).json()["services"] == []
    assert (await client.get("/api/v1/bookings", headers=hdr_own)).json()["total"] == 1
    assert (await client.get("/api/v1/forms/submissions", headers=hdr_own)).json()["total"] == 1
    assert (await client.post("/api/v1/forms/submissions", headers=hdr_own, json={
        "form_id": form_id, "contact_id": contact_id
    })).status_code == 404

    # DB-level ON DELETE RESTRICT blocks hard-deleting service referenced by booking
    conn = sqlite3.connect(_tmp_db.name)
    conn.execute("PRAGMA foreign_keys=ON")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM services WHERE id = ?", (svc_id,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM forms WHERE id = ?", (form_id,))
    conn.close()

    # RBAC: create a staff-role user inside the same workspace
    async with _TestSessionLocal() as db:
        import uuid as _uuid
        staff_user = User(
            email="staff-member@example.com",
            hashed_pw=hash_password("StaffPass123!"),
            full_name="Staff User",
            role=UserRole.staff,
            workspace_id=_uuid.UUID(ws_id),
            token_version=0,
        )
        db.add(staff_user)
        await db.commit()
        staff_tok = create_access_token({
            "sub": str(staff_user.id),
            "role": "staff",
            "ws": ws_id,
            "tv": 0,
        })
    hdr_staff = {"Authorization": f"Bearer {staff_tok}"}

    # Staff ALLOWED to read dashboard/bookings/contacts
    assert (await client.get("/api/v1/dashboard", headers=hdr_staff)).status_code == 200
    assert (await client.get("/api/v1/bookings", headers=hdr_staff)).status_code == 200
    # Staff FORBIDDEN (403) on owner/admin operations
    assert (await client.patch("/api/v1/workspace", headers=hdr_staff, json={"name": "Hijacked"})).status_code == 403
    assert (await client.get("/api/v1/workspace/integrations", headers=hdr_staff)).status_code == 403
    assert (await client.post("/api/v1/workspace/services", headers=hdr_staff, json={"name": "X"})).status_code == 403
    assert (await client.delete(f"/api/v1/contacts/{contact_id}", headers=hdr_staff)).status_code == 403
    assert (await client.delete(f"/api/v1/bookings/{bk_id}", headers=hdr_staff)).status_code == 403
    assert (await client.post("/api/v1/automation", headers=hdr_staff, json={"name": "R", "trigger": "contact_created", "action": "send_email"})).status_code == 403

    # Token invalidation after password change
    pw_res = await client.post("/api/v1/auth/change-password", headers=hdr_own, json={
        "current_password": "Password123!",
        "new_password": "NewPassword456!",
    })
    assert pw_res.status_code == 200
    new_own_tok = pw_res.json()["access_token"]
    # OLD token MUST now be rejected with 401!
    assert (await client.get("/api/v1/auth/me", headers=hdr_own)).status_code == 401
    # NEW token works!
    assert (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_own_tok}"})).status_code == 200
