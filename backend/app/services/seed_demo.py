"""
Optional CLI seed script for creating a realistic CareOps demo workspace.
Run manually: python -m app.services.seed_demo
API endpoints NEVER fall back to this data automatically.
"""
import asyncio
from datetime import datetime, timedelta
import sys

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.models.models import (
    Booking,
    BookingStatus,
    Contact,
    Form,
    FormStatus,
    FormSubmission,
    InventoryItem,
    InventoryTransaction,
    Message,
    MessageChannel,
    MessageDirection,
    Service,
    Staff,
    User,
    UserRole,
    Workspace,
    DEFAULT_BOOKING_PREFS,
    DEFAULT_OPERATING_HOURS,
    utcnow,
)
from app.services.activity_service import log_activity
from app.services.automation_service import ensure_default_rules


async def seed_demo():
    if (settings.ENVIRONMENT or "").strip().lower() == "production":
        print(
            "ERROR: Demo seeding is disabled when ENVIRONMENT=production. "
            "No accounts were created.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    async with AsyncSessionLocal() as db:
        existing = await db.scalar(select(User).where(User.email == "demo@careops.app"))
        if existing:
            print("Demo account demo@careops.app already exists. Skipping.")
            return

        user = User(
            email="demo@careops.app",
            hashed_pw=hash_password("CareOps123!"),
            full_name="Alex Rivera",
            role=UserRole.owner,
        )
        db.add(user)
        await db.flush()

        ws = Workspace(
            owner_id=user.id,
            name="CareOps Wellness Clinic",
            slug="careops-wellness-clinic",
            business_type="Wellness & Healthcare",
            address="123 Main St, New York, NY 10001",
            timezone="America/New_York",
            contact_email="hello@careops.app",
            phone="+1 555-0100",
            operating_hours=dict(DEFAULT_OPERATING_HOURS),
            booking_preferences={**DEFAULT_BOOKING_PREFS, "auto_confirm": False},
            onboarding_step=8,
            completed_steps=list(range(1, 9)),
            is_active=True,
        )
        db.add(ws)
        await db.flush()
        user.workspace_id = ws.id

        # Staff
        s_owner = Staff(
            workspace_id=ws.id, user_id=user.id, name="Alex Rivera", email="demo@careops.app",
            title="Clinic Director", permissions=["dashboard", "inbox", "bookings", "contacts", "forms", "inventory", "automation", "settings"],
        )
        s_jordan = Staff(
            workspace_id=ws.id, name="Jordan Kim", email="jordan@careops.app",
            title="Receptionist", permissions=["inbox", "bookings", "contacts"],
        )
        s_casey = Staff(
            workspace_id=ws.id, name="Casey Morgan", email="casey@careops.app",
            title="Care Coordinator", permissions=["bookings", "forms", "inventory"],
        )
        db.add_all([s_owner, s_jordan, s_casey])
        await db.flush()

        # Services
        svc_consult = Service(workspace_id=ws.id, name="Initial Consultation", description="Comprehensive 60-minute care assessment.", duration_min=60, price=150.0, location="Office")
        svc_follow = Service(workspace_id=ws.id, name="Follow-up Session", description="Focused 30-minute progress review.", duration_min=30, price=75.0, location="Remote / Video Call")
        svc_assess = Service(workspace_id=ws.id, name="Assessment Package", description="In-depth diagnostic and care plan.", duration_min=90, price=220.0, location="Office")
        db.add_all([svc_consult, svc_follow, svc_assess])
        await db.flush()

        # Contacts
        c1 = Contact(workspace_id=ws.id, name="Sarah Johnson", email="sarah@example.com", phone="+1 555-0101", source="booking", tags=["vip"])
        c2 = Contact(workspace_id=ws.id, name="Marcus Lee", email="marcus@example.com", phone="+1 555-0102", source="form", tags=["new"])
        c3 = Contact(workspace_id=ws.id, name="Priya Sharma", email="priya@example.com", phone="+1 555-0103", source="booking", tags=["regular"])
        c4 = Contact(workspace_id=ws.id, name="Tom Wilson", email="tom@example.com", phone="+1 555-0104", source="booking", tags=[])
        c5 = Contact(workspace_id=ws.id, name="Emma Davis", email="emma@example.com", phone="+1 555-0105", source="public_booking", tags=["regular"])
        db.add_all([c1, c2, c3, c4, c5])
        await db.flush()

        # Bookings around today
        base = utcnow().replace(hour=9, minute=0, second=0, microsecond=0)
        b1 = Booking(workspace_id=ws.id, service_id=svc_consult.id, contact_id=c1.id, staff_id=s_owner.id, scheduled_at=base, end_at=base + timedelta(minutes=60), duration_min=60, price=150.0, status=BookingStatus.confirmed)
        b2 = Booking(workspace_id=ws.id, service_id=svc_follow.id, contact_id=c2.id, staff_id=s_jordan.id, scheduled_at=base + timedelta(hours=2, minutes=30), end_at=base + timedelta(hours=3), duration_min=30, price=75.0, status=BookingStatus.pending)
        b3 = Booking(workspace_id=ws.id, service_id=svc_assess.id, contact_id=c3.id, staff_id=s_casey.id, scheduled_at=base + timedelta(hours=5), end_at=base + timedelta(hours=6, minutes=30), duration_min=90, price=220.0, status=BookingStatus.confirmed)
        b4 = Booking(workspace_id=ws.id, service_id=svc_consult.id, contact_id=c4.id, staff_id=s_owner.id, scheduled_at=base - timedelta(days=2), end_at=base - timedelta(days=2) + timedelta(minutes=60), duration_min=60, price=150.0, status=BookingStatus.completed)
        b5 = Booking(workspace_id=ws.id, service_id=svc_follow.id, contact_id=c5.id, staff_id=s_jordan.id, scheduled_at=base + timedelta(days=1, hours=1), end_at=base + timedelta(days=1, hours=1, minutes=30), duration_min=30, price=75.0, status=BookingStatus.confirmed)
        db.add_all([b1, b2, b3, b4, b5])
        await db.flush()

        # Messages
        now = utcnow()
        db.add_all([
            Message(workspace_id=ws.id, contact_id=c1.id, direction=MessageDirection.inbound, channel=MessageChannel.sms, content="Hi! Looking forward to my appointment today.", is_read=True, sent_at=now - timedelta(hours=2)),
            Message(workspace_id=ws.id, contact_id=c1.id, direction=MessageDirection.outbound, channel=MessageChannel.sms, content="Great! See you at 9 AM. Please bring your ID.", is_read=True, sent_at=now - timedelta(hours=1, minutes=50)),
            Message(workspace_id=ws.id, contact_id=c2.id, direction=MessageDirection.inbound, channel=MessageChannel.email, subject="Reschedule inquiry", content="Can I reschedule my follow-up to 1:00 PM?", is_read=False, sent_at=now - timedelta(minutes=25)),
            Message(workspace_id=ws.id, contact_id=c3.id, direction=MessageDirection.inbound, channel=MessageChannel.sms, content="Thank you for the appointment reminder!", is_read=False, sent_at=now - timedelta(hours=1)),
        ])

        # Forms & Submissions
        f_intake = Form(workspace_id=ws.id, name="Client Intake Form", description="Standard pre-visit client details.", form_type="intake", is_required=True, send_on_booking=True, fields=[{"key": "allergies", "label": "Allergies", "type": "text", "required": False}, {"key": "emergency_contact", "label": "Emergency Contact", "type": "text", "required": True}])
        f_consent = Form(workspace_id=ws.id, name="Consent Agreement", description="Service terms and privacy acknowledgment.", form_type="agreement", is_required=True, send_on_booking=True, fields=[{"key": "agreed", "label": "I agree to terms", "type": "checkbox", "required": True}])
        db.add_all([f_intake, f_consent])
        await db.flush()

        db.add_all([
            FormSubmission(workspace_id=ws.id, form_id=f_intake.id, booking_id=b1.id, contact_id=c1.id, status=FormStatus.completed, data={"emergency_contact": "Jordan Johnson"}, submitted_at=now - timedelta(hours=5), due_at=base),
            FormSubmission(workspace_id=ws.id, form_id=f_consent.id, booking_id=b2.id, contact_id=c2.id, status=FormStatus.pending, due_at=now + timedelta(days=2)),
            FormSubmission(workspace_id=ws.id, form_id=f_intake.id, booking_id=b4.id, contact_id=c4.id, status=FormStatus.overdue, due_at=now - timedelta(days=1)),
        ])

        # Inventory
        inv_defs = [
            ("Consultation Packs", "PKG-001", "Kits", 12, 50, 15, "pcs", 8.5),
            ("Assessment Forms", "FRM-002", "Paper", 3, 40, 20, "pcs", 1.2),
            ("Sterilization Kits", "STZ-003", "Medical", 8, 30, 10, "kits", 14.0),
            ("Disposable Gloves", "GLV-004", "Medical", 45, 60, 20, "boxes", 11.0),
            ("Office Supplies", "OFF-005", "General", 22, 40, 10, "sets", 18.0),
        ]
        for name, sku, cat, qty, maxq, thr, unit, cost in inv_defs:
            it = InventoryItem(workspace_id=ws.id, name=name, sku=sku, category=cat, quantity=qty, max_quantity=maxq, low_threshold=thr, unit=unit, unit_cost=cost)
            db.add(it)
            await db.flush()
            db.add(InventoryTransaction(workspace_id=ws.id, item_id=it.id, user_id=user.id, change_type="initial", quantity_delta=qty, quantity_after=qty, reason="Initial seed stock"))

        await ensure_default_rules(db, ws.id)
        await log_activity(db, ws.id, "workspace", "seeded", "Demo workspace seeded via CLI.", actor_id=user.id, actor_name=user.full_name)
        await db.commit()
        print("Seeded demo workspace: demo@careops.app / CareOps123!")
        print("Public booking slug: careops-wellness-clinic")


if __name__ == "__main__":
    asyncio.run(seed_demo())
