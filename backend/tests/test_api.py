"""
Comprehensive CareOps Backend API Test Suite.
Runs against an isolated temporary SQLite database and verifies:
- Auth & JWT protection
- Multi-tenant workspace isolation
- Onboarding persistence & activation
- Full CRUD for services, staff, contacts, bookings, inbox, forms, inventory, automation
- Booking overlap prevention (409)
- Honest integration reporting (never faking external delivery)
- Dynamic dashboard aggregation
- Public booking & contact workflows
"""
from datetime import datetime, timedelta
import os
import tempfile

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# Isolate test database before importing app modules
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp_db.name}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-plenty-long-for-hs256-signing"

from app.core.database import create_tables, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest_asyncio.fixture(scope="module")
async def client():
    await create_tables()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    await engine.dispose()
    try:
        os.unlink(_tmp_db.name)
    except OSError:
        pass


@pytest.mark.asyncio
async def test_health_and_root(client: AsyncClient):
    r = await client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy"
    assert body["database"] == "connected"

    r2 = await client.get("/")
    assert r2.status_code == 200


@pytest.mark.asyncio
async def test_unauthenticated_requests_rejected(client: AsyncClient):
    for path in [
        "/api/v1/auth/me",
        "/api/v1/dashboard",
        "/api/v1/workspace",
        "/api/v1/contacts",
        "/api/v1/bookings",
        "/api/v1/inbox/conversations",
        "/api/v1/forms",
        "/api/v1/inventory",
        "/api/v1/automation",
    ]:
        r = await client.get(path)
        assert r.status_code == 401, f"Expected 401 for {path}, got {r.status_code}"


@pytest.mark.asyncio
async def test_full_business_workflow_and_isolation(client: AsyncClient):
    # 1. Signup Business A
    res_a = await client.post("/api/v1/auth/signup", json={
        "email": "owner-a@example.com",
        "password": "Password123!",
        "full_name": "Alice Owner",
        "business_name": "Alpha Wellness",
    })
    assert res_a.status_code == 201, res_a.text
    token_a = res_a.json()["access_token"]
    slug_a = res_a.json()["workspace"]["slug"]
    hdr_a = {"Authorization": f"Bearer {token_a}"}

    # Duplicate signup fails
    dup = await client.post("/api/v1/auth/signup", json={
        "email": "owner-a@example.com",
        "password": "Password123!",
        "full_name": "Alice Two",
    })
    assert dup.status_code == 400

    # Login & /me
    login = await client.post("/api/v1/auth/login", json={
        "email": "owner-a@example.com",
        "password": "Password123!",
    })
    assert login.status_code == 200
    bad_login = await client.post("/api/v1/auth/login", json={
        "email": "owner-a@example.com",
        "password": "wrong",
    })
    assert bad_login.status_code == 401

    me = await client.get("/api/v1/auth/me", headers=hdr_a)
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "owner-a@example.com"

    # 2. Onboarding update & activation
    ws_upd = await client.patch("/api/v1/workspace", headers=hdr_a, json={
        "business_type": "Wellness Clinic",
        "address": "100 Test Ave",
        "onboarding_step": 4,
        "completed_steps": [1, 2, 3],
    })
    assert ws_upd.status_code == 200
    assert ws_upd.json()["onboarding_step"] == 4
    assert ws_upd.json()["completed_steps"] == [1, 2, 3]

    act = await client.post("/api/v1/workspace/activate", headers=hdr_a)
    assert act.status_code == 200
    assert act.json()["activated"] is True

    # 3. Create Service & Staff
    svc_res = await client.post("/api/v1/workspace/services", headers=hdr_a, json={
        "name": "Deep Tissue Massage",
        "duration_min": 60,
        "price": 120.0,
        "location": "Studio A",
    })
    assert svc_res.status_code == 201
    svc_id = svc_res.json()["id"]

    staff_res = await client.post("/api/v1/workspace/staff", headers=hdr_a, json={
        "name": "Jordan Therapist",
        "email": "jordan@alpha.example.com",
        "title": "Therapist",
        "permissions": ["inbox", "bookings"],
    })
    assert staff_res.status_code == 201
    staff_id = staff_res.json()["id"]

    # 4. Forms
    form_res = await client.post("/api/v1/forms", headers=hdr_a, json={
        "name": "Intake Questionnaire",
        "form_type": "intake",
        "send_on_booking": True,
        "fields": [{"key": "notes", "label": "Health Notes", "type": "text", "required": False}],
    })
    assert form_res.status_code == 201
    form_id = form_res.json()["id"]

    # 5. Contacts + honest automation status (unconfigured email)
    contact_res = await client.post("/api/v1/contacts", headers=hdr_a, json={
        "name": "Sarah Client",
        "email": "sarah@example.com",
        "phone": "+15550101",
        "tags": ["vip"],
    })
    assert contact_res.status_code == 201
    contact_id = contact_res.json()["id"]
    auto_res = contact_res.json()["automation_results"]
    assert any(r["status"] == "unconfigured" for r in auto_res)

    # Search contacts
    c_search = await client.get("/api/v1/contacts?search=Sarah&tag=vip", headers=hdr_a)
    assert c_search.status_code == 200
    assert c_search.json()["total"] == 1

    # 6. Bookings + overlap rejection + status workflow
    slot_dt = (datetime.now() + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
    bk_res = await client.post("/api/v1/bookings", headers=hdr_a, json={
        "service_id": svc_id,
        "contact_id": contact_id,
        "staff_id": staff_id,
        "scheduled_at": slot_dt.isoformat(),
        "notes": "First session",
    })
    assert bk_res.status_code == 201, bk_res.text
    bk_id = bk_res.json()["id"]

    # Overlapping booking MUST return 409
    overlap = await client.post("/api/v1/bookings", headers=hdr_a, json={
        "service_id": svc_id,
        "contact_id": contact_id,
        "staff_id": staff_id,
        "scheduled_at": (slot_dt + timedelta(minutes=30)).isoformat(),
    })
    assert overlap.status_code == 409

    # Booking auto-created a form submission
    subs = await client.get("/api/v1/forms/submissions", headers=hdr_a)
    assert subs.status_code == 200
    assert subs.json()["total"] == 1
    sub_id = subs.json()["submissions"][0]["id"]

    # Send form reminder + complete submission
    rem = await client.post(f"/api/v1/forms/submissions/{sub_id}/remind", headers=hdr_a)
    assert rem.status_code == 200
    assert rem.json()["reminder_count"] == 1

    comp_sub = await client.patch(f"/api/v1/forms/submissions/{sub_id}", headers=hdr_a, json={
        "status": "completed",
        "data": {"notes": "None"},
    })
    assert comp_sub.status_code == 200
    assert comp_sub.json()["status"] == "completed"

    # Confirm then complete booking
    assert (await client.patch(f"/api/v1/bookings/{bk_id}/status", headers=hdr_a, json={"status": "confirmed"})).status_code == 200
    assert (await client.patch(f"/api/v1/bookings/{bk_id}/status", headers=hdr_a, json={"status": "completed"})).status_code == 200

    # 7. Inbox & AI suggestion (template fallback clearly labeled)
    in_msg = await client.post("/api/v1/inbox/messages", headers=hdr_a, json={
        "contact_id": contact_id,
        "direction": "inbound",
        "channel": "email",
        "content": "Can I reschedule my appointment to next week?",
    })
    assert in_msg.status_code == 201

    ai = await client.post("/api/v1/inbox/ai-suggest", headers=hdr_a, json={"contact_id": contact_id})
    assert ai.status_code == 200
    assert ai.json()["source"] == "template"
    assert "reschedule" in ai.json()["suggestion"].lower()

    out_msg = await client.post("/api/v1/inbox/messages", headers=hdr_a, json={
        "contact_id": contact_id,
        "direction": "outbound",
        "channel": "email",
        "content": "Happy to help reschedule!",
    })
    assert out_msg.status_code == 201
    assert out_msg.json()["automation_paused"] is True
    assert out_msg.json()["delivery_status"] == "unconfigured"

    # 8. Inventory CRUD + negative guard + low-stock alert + transactions
    inv = await client.post("/api/v1/inventory", headers=hdr_a, json={
        "name": "Massage Oil",
        "quantity": 6,
        "low_threshold": 5,
        "unit": "bottles",
        "unit_cost": 18.0,
    })
    assert inv.status_code == 201
    item_id = inv.json()["id"]

    # Negative stock blocked
    bad_adj = await client.post(f"/api/v1/inventory/{item_id}/adjust", headers=hdr_a, json={
        "quantity_delta": -10,
        "change_type": "usage",
    })
    assert bad_adj.status_code == 400

    # Trigger low stock alert
    adj = await client.post(f"/api/v1/inventory/{item_id}/adjust", headers=hdr_a, json={
        "quantity_delta": -3,
        "change_type": "usage",
        "reason": "Daily clinic use",
    })
    assert adj.status_code == 200
    assert adj.json()["quantity"] == 3
    assert adj.json()["status"] == "low"

    txs = await client.get(f"/api/v1/inventory/{item_id}/transactions", headers=hdr_a)
    assert txs.status_code == 200
    assert len(txs.json()["transactions"]) == 2

    # 9. Automation rules & logs
    rules = await client.get("/api/v1/automation", headers=hdr_a)
    assert rules.status_code == 200
    assert rules.json()["total"] >= 7
    logs = await client.get("/api/v1/automation/logs", headers=hdr_a)
    assert logs.status_code == 200
    assert len(logs.json()["logs"]) >= 1

    # 10. Public booking page & submission (no auth required)
    pub_page = await client.get(f"/api/v1/public/book/{slug_a}")
    assert pub_page.status_code == 200
    assert len(pub_page.json()["services"]) == 1

    pub_date = (datetime.now() + timedelta(days=5))
    # Ensure weekday
    while pub_date.weekday() >= 5:
        pub_date += timedelta(days=1)
    pub_date_str = pub_date.strftime("%Y-%m-%d")

    slots = await client.get(f"/api/v1/public/book/{slug_a}/slots?service_id={svc_id}&date={pub_date_str}")
    assert slots.status_code == 200
    assert "09:00" in slots.json()["available_slots"]

    pub_bk = await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_id,
        "date": pub_date_str,
        "time": "09:00",
        "name": "Public Guest",
        "email": "guest@example.com",
        "phone": "+15559999",
    })
    assert pub_bk.status_code == 201

    # Duplicate public slot rejected (409)
    pub_bk_dup = await client.post(f"/api/v1/public/book/{slug_a}", json={
        "service_id": svc_id,
        "date": pub_date_str,
        "time": "09:00",
        "name": "Other Guest",
        "email": "other@example.com",
    })
    assert pub_bk_dup.status_code == 409

    # 11. Dynamic Dashboard reflects real DB totals
    dash = await client.get("/api/v1/dashboard", headers=hdr_a)
    assert dash.status_code == 200
    d = dash.json()
    assert d["bookings"]["total"] == 2
    assert d["revenue"]["completed"] == 120.0
    assert d["contacts"]["total"] == 2
    assert d["inventory"]["low_stock_count"] == 1
    assert len(d["recent_activities"]) > 0

    # 12. Business-level Data Isolation Check (Workspace B cannot see A's data!)
    res_b = await client.post("/api/v1/auth/signup", json={
        "email": "owner-b@example.com",
        "password": "Password123!",
        "full_name": "Bob Owner",
        "business_name": "Beta Salon",
    })
    assert res_b.status_code == 201
    hdr_b = {"Authorization": f"Bearer {res_b.json()['access_token']}"}

    assert (await client.get("/api/v1/contacts", headers=hdr_b)).json()["total"] == 0
    assert (await client.get(f"/api/v1/contacts/{contact_id}", headers=hdr_b)).status_code == 404
    assert (await client.get("/api/v1/bookings", headers=hdr_b)).json()["total"] == 0
    assert (await client.get("/api/v1/inventory", headers=hdr_b)).json()["total"] == 0
    assert (await client.patch(f"/api/v1/inventory/{item_id}", headers=hdr_b, json={"name": "Hacked"})).status_code == 404
    assert (await client.delete(f"/api/v1/contacts/{contact_id}", headers=hdr_b)).status_code == 404
