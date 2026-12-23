"""
P0 Security & Data-Integrity Regression Test Suite.
Covers:
1. Cross-workspace foreign-key injection & malformed UUIDs (400/404, never 500)
2. Strict booking_preferences and operating_hours validation (prevents slot_interval_min=0 DoS)
3. Public booking guardrails (inactive workspace, disabled public booking, past date, closed day, invalid staff, buffer_min, rate limiting)
4. CORS tightening & production SECRET_KEY placeholder rejection
"""
from datetime import datetime, timedelta
import os
import tempfile

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp_db.name}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SECRET_KEY"] = "p0-test-secret-key-plenty-long-for-hs256-signing"

from app.core.config import Settings  # noqa: E402
from app.core.database import create_tables, engine  # noqa: E402
from app.core.rate_limit import rate_limiter  # noqa: E402
from app.main import app  # noqa: E402


@pytest_asyncio.fixture(scope="module")
async def client():
    await create_tables()
    rate_limiter.reset()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await engine.dispose()
    try:
        os.unlink(_tmp_db.name)
    except OSError:
        pass


def _next_weekday(days_ahead: int = 3) -> str:
    d = datetime.now() + timedelta(days=days_ahead)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def _next_sunday() -> str:
    d = datetime.now() + timedelta(days=1)
    while d.weekday() != 6:
        d += timedelta(days=1)
    return d.strftime("%Y-%m-%d")


@pytest.mark.asyncio
async def test_cors_and_production_secret_hardening():
    # Default config must NOT use wildcard *.vercel.app regex
    dev_cfg = Settings(_env_file=None, ENVIRONMENT="development")
    assert dev_cfg.ALLOWED_ORIGIN_REGEX == ""

    # Production config rejects missing, short, and placeholder secrets
    for bad in ("", "too-short", "replace-with-a-strong-random-secret-at-least-32-chars", "change-this-in-production-min-32-chars-long"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=bad)

    ok_cfg = Settings(
        _env_file=None,
        ENVIRONMENT="production",
        SECRET_KEY="x9K#mP2vQ8rT5wZ1bN4cF7hJ0lM3pS6uY9aD2eG5iK8",
    )
    assert ok_cfg.ENVIRONMENT == "production"


@pytest.mark.asyncio
async def test_p0_cors_preflight_blocks_evil_vercel_origin(client: AsyncClient):
    r_evil = await client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "https://evil-attacker.vercel.app",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r_evil.headers.get("access-control-allow-origin") is None

    r_dev = await client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r_dev.headers.get("access-control-allow-origin") == "http://localhost:3000"


@pytest.mark.asyncio
async def test_p0_cross_workspace_fks_preferences_and_public_guardrails(client: AsyncClient):
    # Setup Tenant A (activated) and Tenant B (initially inactive)
    res_a = await client.post("/api/v1/auth/signup", json={
        "email": "p0-a@example.com",
        "password": "Password123!",
        "full_name": "Tenant A",
        "business_name": "P0 Alpha Clinic",
    })
    assert res_a.status_code == 201
    hdr_a = {"Authorization": f"Bearer {res_a.json()['access_token']}"}
    slug_a = res_a.json()["workspace"]["slug"]

    res_b = await client.post("/api/v1/auth/signup", json={
        "email": "p0-b@example.com",
        "password": "Password123!",
        "full_name": "Tenant B",
        "business_name": "P0 Beta Clinic",
    })
    assert res_b.status_code == 201
    hdr_b = {"Authorization": f"Bearer {res_b.json()['access_token']}"}
    slug_b = res_b.json()["workspace"]["slug"]

    # Create Tenant A records
    svc_a = (await client.post("/api/v1/workspace/services", headers=hdr_a, json={
        "name": "Therapy", "duration_min": 60, "price": 100.0
    })).json()["id"]
    staff_a = (await client.post("/api/v1/workspace/staff", headers=hdr_a, json={
        "name": "Dr A", "email": "dra@example.com"
    })).json()["id"]
    contact_a = (await client.post("/api/v1/contacts", headers=hdr_a, json={
        "name": "Client A", "email": "clienta@example.com"
    })).json()["id"]
    wkday = _next_weekday(4)
    bk_a = (await client.post("/api/v1/bookings", headers=hdr_a, json={
        "service_id": svc_a, "contact_id": contact_a, "staff_id": staff_a,
        "scheduled_at": f"{wkday}T10:00:00",
    })).json()["id"]

    # Create Tenant B records
    svc_b = (await client.post("/api/v1/workspace/services", headers=hdr_b, json={
        "name": "Consult B", "duration_min": 30, "price": 50.0
    })).json()["id"]
    contact_b = (await client.post("/api/v1/contacts", headers=hdr_b, json={
        "name": "Client B", "email": "clientb@example.com"
    })).json()["id"]
    form_b = (await client.post("/api/v1/forms", headers=hdr_b, json={
        "name": "Intake B", "send_on_booking": False
    })).json()["id"]
    bk_b = (await client.post("/api/v1/bookings", headers=hdr_b, json={
        "service_id": svc_b, "contact_id": contact_b,
        "scheduled_at": f"{wkday}T14:00:00",
    })).json()["id"]

    # 1. Cross-workspace FK injection checks
    # Form submission referencing Tenant A's booking_id from Tenant B
    inj_form = await client.post("/api/v1/forms/submissions", headers=hdr_b, json={
        "form_id": form_b, "contact_id": contact_b, "booking_id": bk_a
    })
    assert inj_form.status_code == 404

    # Booking PATCH referencing Tenant A's staff_id from Tenant B
    inj_bk_staff = await client.patch(f"/api/v1/bookings/{bk_b}", headers=hdr_b, json={
        "staff_id": staff_a
    })
    assert inj_bk_staff.status_code == 404

    # Malformed UUIDs return 400 (never 500)
    assert (await client.patch(f"/api/v1/bookings/{bk_b}", headers=hdr_b, json={"service_id": "not-a-uuid"})).status_code == 400
    assert (await client.patch(f"/api/v1/bookings/{bk_b}", headers=hdr_b, json={"staff_id": "not-a-uuid"})).status_code == 400
    assert (await client.get(f"/api/v1/bookings/availability?service_id={svc_b}&date={wkday}&staff_id=bad", headers=hdr_b)).status_code == 400
    assert (await client.get(f"/api/v1/bookings/availability?service_id={svc_b}&date={wkday}&staff_id={staff_a}", headers=hdr_b)).status_code == 404

    # 2. Explicit staff unassignment via null works
    unassign = await client.patch(f"/api/v1/bookings/{bk_a}", headers=hdr_a, json={"staff_id": None})
    assert unassign.status_code == 200
    assert unassign.json()["staff_id"] is None
    # Re-assign Dr A for buffer test below
    assert (await client.patch(f"/api/v1/bookings/{bk_a}", headers=hdr_a, json={"staff_id": staff_a})).status_code == 200

    # 3. Strict booking_preferences & operating_hours validation
    for bad_prefs in [
        {"slot_interval_min": 0},
        {"slot_interval_min": -15},
        {"slot_interval_min": 500},
        {"buffer_min": -5},
        {"currency": "usd"},
    ]:
        r = await client.patch("/api/v1/workspace", headers=hdr_a, json={"booking_preferences": bad_prefs})
        assert r.status_code == 422, f"Expected 422 for {bad_prefs}, got {r.status_code}"

    for bad_hours in [
        {"0": {"enabled": True, "open": "17:00", "close": "09:00"}},
        {"0": {"enabled": True, "open": "25:00", "close": "26:00"}},
        {"9": {"enabled": True, "open": "09:00", "close": "17:00"}},
    ]:
        r = await client.patch("/api/v1/workspace", headers=hdr_a, json={"operating_hours": bad_hours})
        assert r.status_code == 422, f"Expected 422 for {bad_hours}, got {r.status_code}"

    assert (await client.patch("/api/v1/workspace", headers=hdr_a, json={"timezone": "Invalid/Zone"})).status_code == 422

    # Valid preferences with 15-min buffer & 30-min interval
    ok_pref = await client.patch("/api/v1/workspace", headers=hdr_a, json={
        "booking_preferences": {
            "slot_interval_min": 30,
            "buffer_min": 15,
            "auto_confirm": False,
            "allow_public_booking": True,
            "currency": "USD",
        }
    })
    assert ok_pref.status_code == 200

    # 4. Inactive workspace rejects public bookings & inquiries
    r_inactive = await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "date": wkday, "time": "12:00", "name": "Guest", "email": "g@example.com"
    })
    assert r_inactive.status_code == 403
    assert (await client.get(f"/api/v1/public/book/{slug_a}/slots?service_id={svc_a}&date={wkday}")).status_code == 403
    assert (await client.post(f"/api/v1/public/contact/{slug_a}", json={
        "name": "Guest", "email": "g@example.com", "message": "Hi"
    })).status_code == 403

    # Activate Tenant A
    assert (await client.post("/api/v1/workspace/activate", headers=hdr_a)).status_code == 200

    # Past date rejected (400)
    past = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")
    assert (await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "date": past, "time": "10:00", "name": "Guest", "email": "g@example.com"
    })).status_code == 400

    # Closed Sunday rejected (400)
    sun = _next_sunday()
    assert (await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "date": sun, "time": "10:00", "name": "Guest", "email": "g@example.com"
    })).status_code == 400

    # Outside hours (03:00) rejected (400)
    assert (await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "date": wkday, "time": "03:00", "name": "Guest", "email": "g@example.com"
    })).status_code == 400

    # Cross-workspace service/staff rejected on public endpoint
    assert (await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_b, "date": wkday, "time": "12:00", "name": "Guest", "email": "g@example.com"
    })).status_code == 404

    assert (await client.post("/api/v1/workspace/activate", headers=hdr_b)).status_code == 200
    assert (await client.post(f"/api/v1/public/book/{slug_b}", json={
        "service_id": svc_b, "staff_id": staff_a, "date": wkday, "time": "12:00", "name": "Guest", "email": "g@example.com"
    })).status_code == 404
    assert (await client.get(f"/api/v1/public/book/{slug_a}/slots?service_id={svc_a}&date={wkday}&staff_id=bad")).status_code == 400

    # Buffer enforcement: booking exists 10:00-11:00 with 15-min buffer -> 11:00 must NOT be available!
    slots_res = await client.get(f"/api/v1/public/book/{slug_a}/slots?service_id={svc_a}&date={wkday}&staff_id={staff_a}")
    assert slots_res.status_code == 200
    assert "11:00" not in slots_res.json()["available_slots"]
    assert "11:30" in slots_res.json()["available_slots"]

    assert (await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "staff_id": staff_a, "date": wkday, "time": "11:00",
        "name": "Buf Test", "email": "buf@example.com",
    })).status_code == 409

    # Valid booking respecting buffer succeeds
    ok_pub = await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "staff_id": staff_a, "date": wkday, "time": "11:30",
        "name": "Valid Guest", "email": "validguest@example.com",
    })
    assert ok_pub.status_code == 201

    # Disabled public booking rejected (403)
    await client.patch("/api/v1/workspace", headers=hdr_a, json={
        "booking_preferences": {
            "slot_interval_min": 30,
            "buffer_min": 15,
            "auto_confirm": False,
            "allow_public_booking": False,
            "currency": "USD",
        }
    })
    assert (await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_a, "date": wkday, "time": "14:00", "name": "Blocked", "email": "b@example.com"
    })).status_code == 403

    # 5. Rate limiting triggers 429 after 10 public booking attempts in 60s
    rate_limiter.reset()
    statuses = []
    for _ in range(11):
        r = await client.post(f"/api/v1/public/book/{slug_b}", json={
            "service_id": svc_b, "date": past, "time": "10:00", "name": "Spam", "email": "spam@example.com"
        })
        statuses.append(r.status_code)
    assert statuses[-1] == 429
