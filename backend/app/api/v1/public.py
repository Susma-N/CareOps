# app/api/v1/public.py
from datetime import date as dt_date, datetime, timedelta, timezone
import hashlib
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import serialize_user, serialize_workspace
from app.api.v1.bookings import (
    _extract_booking_prefs,
    _parse_hhmm,
    _parse_uuid,
    acquire_booking_lock,
    check_overlap,
    compute_available_slots,
)
from app.api.v1.forms import validate_form_submission_data
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import get_client_ip, rate_limiter
from app.core.security import create_access_token, hash_password
from app.core.timezone_utils import utc_now_naive
from app.models.models import (
    Booking,
    BookingStatus,
    Contact,
    Form,
    FormStatus,
    FormSubmission,
    Message,
    MessageChannel,
    MessageDirection,
    Service,
    Staff,
    StaffInvitation,
    User,
    UserRole,
    Workspace,
)
from app.schemas.schemas import PublicBookingRequest, PublicContactRequest
from app.services.activity_service import log_activity
from app.services.automation_service import AutomationTrigger, fire_automation

router = APIRouter()


def _workspace_now_naive(tz_name: Optional[str]) -> datetime:
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except ZoneInfoNotFoundError:
        tz = timezone.utc
    return datetime.now(tz).replace(tzinfo=None)


def _ensure_public_booking_allowed(ws: Workspace) -> None:
    if not ws.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This workspace is not currently accepting online bookings.",
        )
    if not bool((ws.booking_preferences or {}).get("allow_public_booking", True)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Online bookings are currently disabled for this workspace.",
        )


@router.get("/book/{workspace_slug}")
async def get_booking_page(workspace_slug: str, db: AsyncSession = Depends(get_db)):
    ws = await db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
    if not ws:
        raise HTTPException(status_code=404, detail="Booking page not found")

    services = (
        await db.scalars(
            select(Service).where(Service.workspace_id == ws.id, Service.is_active == True)
        )
    ).all()
    staff_members = (
        await db.scalars(
            select(Staff).where(Staff.workspace_id == ws.id, Staff.is_active == True)
        )
    ).all()

    prefs = ws.booking_preferences or {}
    return {
        "workspace": {
            "name": ws.name,
            "slug": ws.slug,
            "business_type": ws.business_type,
            "address": ws.address or "",
            "timezone": ws.timezone,
            "contact_email": ws.contact_email or "",
            "phone": ws.phone or "",
            "operating_hours": ws.operating_hours or {},
            "currency": prefs.get("currency", "USD"),
            "is_active": ws.is_active,
            "allow_public_booking": bool(prefs.get("allow_public_booking", True)),
        },
        "services": [
            {
                "id": str(s.id),
                "name": s.name,
                "description": s.description or "",
                "duration_min": s.duration_min,
                "price": float(s.price or 0),
                "location": s.location or "Office",
            }
            for s in services
        ],
        "staff": [
            {"id": str(st.id), "name": st.name, "title": st.title or "Staff Member"}
            for st in staff_members
        ],
    }


@router.get("/book/{workspace_slug}/slots")
async def get_public_slots(
    workspace_slug: str,
    service_id: str,
    date: str,
    request: Request,
    staff_id: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("public_slots", f"{ip}:{workspace_slug}", max_requests=60, window_seconds=60)

    ws = await db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    _ensure_public_booking_allowed(ws)

    sid = _parse_uuid(service_id, "service_id")
    staff_uuid = _parse_uuid(staff_id, "staff_id") if staff_id else None
    try:
        target = dt_date.fromisoformat(date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (expected YYYY-MM-DD)")

    service = await db.scalar(
        select(Service).where(Service.id == sid, Service.workspace_id == ws.id, Service.is_active == True)
    )
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")

    if staff_uuid is not None:
        staff = await db.scalar(
            select(Staff).where(Staff.id == staff_uuid, Staff.workspace_id == ws.id, Staff.is_active == True)
        )
        if not staff:
            raise HTTPException(status_code=404, detail="Staff member not found")

    interval, buffer_min = _extract_booking_prefs(ws.booking_preferences)
    buf_pad = timedelta(minutes=buffer_min)
    day_start = datetime.combine(target, datetime.min.time()) - buf_pad
    day_end = datetime.combine(target, datetime.min.time()) + timedelta(days=1) + buf_pad
    conds = [
        Booking.workspace_id == ws.id,
        Booking.status.notin_([BookingStatus.cancelled, BookingStatus.no_show]),
        Booking.scheduled_at < day_end,
        Booking.end_at > day_start,
    ]
    if staff_uuid is not None:
        conds.append(Booking.staff_id == staff_uuid)
    existing = list((await db.scalars(select(Booking).where(and_(*conds)))).all())
    available, unavailable = compute_available_slots(
        target, service.duration_min, ws.operating_hours or {}, existing, interval, buffer_min
    )

    # Filter out slots that are already in the past in workspace timezone
    ws_now = _workspace_now_naive(ws.timezone)
    if target < ws_now.date():
        available = []
    elif target == ws_now.date():
        available = [
            slot for slot in available
            if datetime.combine(target, datetime.min.time()).replace(
                hour=int(slot.split(":")[0]), minute=int(slot.split(":")[1])
            ) > ws_now
        ]

    return {
        "date": date,
        "buffer_min": buffer_min,
        "available_slots": available,
        "unavailable_slots": unavailable,
    }


@router.post("/book/{workspace_slug}", status_code=status.HTTP_201_CREATED)
async def submit_booking(
    workspace_slug: str,
    data: PublicBookingRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("public_book", f"{ip}:{workspace_slug}", max_requests=10, window_seconds=60)

    ws = await db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
    if not ws:
        raise HTTPException(status_code=404, detail="Booking page not found")
    _ensure_public_booking_allowed(ws)

    sid = _parse_uuid(data.service_id, "service_id")
    staff_uuid = _parse_uuid(data.staff_id, "staff_id") if data.staff_id else None
    try:
        target_date = dt_date.fromisoformat(data.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (expected YYYY-MM-DD)")

    hm = _parse_hhmm(data.time)
    if not hm:
        raise HTTPException(status_code=400, detail="Invalid time format (expected HH:MM)")
    hour, minute = hm

    service = await db.scalar(
        select(Service).where(Service.id == sid, Service.workspace_id == ws.id, Service.is_active == True)
    )
    if not service:
        raise HTTPException(status_code=404, detail="Selected service not found")

    if staff_uuid is not None:
        staff = await db.scalar(
            select(Staff).where(Staff.id == staff_uuid, Staff.workspace_id == ws.id, Staff.is_active == True)
        )
        if not staff:
            raise HTTPException(status_code=404, detail="Selected staff member not found")

    start_at = datetime(target_date.year, target_date.month, target_date.day, hour, minute)
    end_at = start_at + timedelta(minutes=service.duration_min)

    ws_now = _workspace_now_naive(ws.timezone)
    if start_at <= ws_now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Appointment time must be in the future.",
        )

    # Validate operating hours / enabled day / slot interval / buffer rules
    interval, buffer_min = _extract_booking_prefs(ws.booking_preferences)
    all_open_slots, _ = compute_available_slots(
        target_date, service.duration_min, ws.operating_hours or {}, [], interval, buffer_min
    )
    slot_label = f"{hour:02d}:{minute:02d}"
    if slot_label not in all_open_slots:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected date or time is outside business operating hours or invalid slot interval.",
        )

    await acquire_booking_lock(db, ws.id)
    if await check_overlap(db, ws.id, start_at, end_at, staff_id=staff_uuid, buffer_min=buffer_min):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That time slot is no longer available. Please choose another time.",
        )

    # Reuse existing contact by email within workspace or create a new one
    email_norm = data.email.strip().lower()
    contact = await db.scalar(
        select(Contact).where(Contact.workspace_id == ws.id, Contact.email == email_norm)
    )
    if not contact:
        try:
            async with db.begin_nested():
                contact = Contact(
                    workspace_id=ws.id,
                    name=data.name.strip(),
                    email=email_norm,
                    phone=(data.phone or "").strip(),
                    source="public_booking",
                    tags=["new"],
                )
                db.add(contact)
                await db.flush()
        except IntegrityError:
            contact = await db.scalar(
                select(Contact).where(Contact.workspace_id == ws.id, Contact.email == email_norm)
            )

    auto_confirm = bool((ws.booking_preferences or {}).get("auto_confirm", False))
    booking = Booking(
        workspace_id=ws.id,
        service_id=service.id,
        contact_id=contact.id,
        staff_id=staff_uuid,
        scheduled_at=start_at,
        end_at=end_at,
        duration_min=service.duration_min,
        price=service.price,
        status=BookingStatus.confirmed if auto_confirm else BookingStatus.pending,
        notes=data.notes or "",
        source="public",
    )
    db.add(booking)
    await db.flush()

    post_forms = (
        await db.scalars(
            select(Form).where(Form.workspace_id == ws.id, Form.is_active == True, Form.send_on_booking == True)
        )
    ).all()
    for form in post_forms:
        db.add(
            FormSubmission(
                workspace_id=ws.id,
                form_id=form.id,
                booking_id=booking.id,
                contact_id=contact.id,
                status=FormStatus.pending,
                due_at=start_at,
            )
        )

    auto_results = await fire_automation(
        db,
        ws.id,
        AutomationTrigger.BOOKING_CREATED,
        {
            "contact_id": str(contact.id),
            "booking_id": str(booking.id),
            "name": contact.name,
            "email": contact.email,
            "phone": contact.phone,
            "service_name": service.name,
            "date": data.date,
            "time": slot_label,
            "location": service.location or "Office",
            "duration": service.duration_min,
            "workspace_name": ws.name,
        },
    )
    await log_activity(
        db, ws.id, "booking", "public_booking",
        f"Public booking for '{service.name}' submitted by {contact.name} ({data.date} {slot_label}).",
        actor_name=contact.name, entity_id=str(booking.id),
    )

    return {
        "booking_id": str(booking.id),
        "status": booking.status.value,
        "service_name": service.name,
        "date": data.date,
        "time": slot_label,
        "duration_min": service.duration_min,
        "location": service.location or "Office",
        "price": float(service.price or 0),
        "automation_results": auto_results,
        "message": "Your booking request has been saved!",
    }


@router.post("/contact/{workspace_slug}", status_code=status.HTTP_201_CREATED)
async def submit_contact(
    workspace_slug: str,
    data: PublicContactRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("public_contact", f"{ip}:{workspace_slug}", max_requests=15, window_seconds=60)

    ws = await db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    if not ws.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This workspace is not currently accepting inquiries.",
        )

    email_norm = data.email.strip().lower()
    contact = await db.scalar(
        select(Contact).where(Contact.workspace_id == ws.id, Contact.email == email_norm)
    )
    if not contact:
        try:
            async with db.begin_nested():
                contact = Contact(
                    workspace_id=ws.id,
                    name=data.name.strip(),
                    email=email_norm,
                    phone=(data.phone or "").strip(),
                    source="form",
                    tags=["new"],
                )
                db.add(contact)
                await db.flush()
        except IntegrityError:
            contact = await db.scalar(
                select(Contact).where(Contact.workspace_id == ws.id, Contact.email == email_norm)
            )

    msg = Message(
        workspace_id=ws.id,
        contact_id=contact.id,
        direction=MessageDirection.inbound,
        channel=MessageChannel.email,
        subject="New Contact Form Inquiry",
        content=data.message.strip(),
        delivery_status="received",
        is_automated=False,
        is_read=False,
    )
    db.add(msg)
    await db.flush()

    auto_results = await fire_automation(
        db,
        ws.id,
        AutomationTrigger.CONTACT_CREATED,
        {
            "contact_id": str(contact.id),
            "name": contact.name,
            "email": contact.email,
            "phone": contact.phone,
            "workspace_name": ws.name,
            "booking_url": f"{settings.PUBLIC_APP_URL}/book/{ws.slug}",
        },
    )
    await log_activity(
        db, ws.id, "contact", "public_inquiry",
        f"New contact inquiry from {contact.name}.",
        actor_name=contact.name, entity_id=str(contact.id),
    )

    return {
        "contact_id": str(contact.id),
        "message_id": str(msg.id),
        "automation_results": auto_results,
        "message": "Thanks for reaching out! Your message has been received.",
    }


# ── Public Custom Form View & Submission (P3) ──────────────────
class PublicFormSubmitRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    phone: Optional[str] = ""
    data: dict = Field(default_factory=dict)


@router.get("/forms/{workspace_slug}/{form_id}")
async def get_public_form(
    workspace_slug: str,
    form_id: str,
    db: AsyncSession = Depends(get_db),
):
    ws = await db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
    if not ws or not ws.is_active:
        raise HTTPException(status_code=404, detail="Form not found")
    fid = _parse_uuid(form_id, "form_id")
    form = await db.scalar(
        select(Form).where(Form.id == fid, Form.workspace_id == ws.id, Form.is_active == True)
    )
    if not form:
        raise HTTPException(status_code=404, detail="Form is not active or not found")
    return {
        "workspace": {"name": ws.name, "slug": ws.slug, "address": ws.address or ""},
        "form": {
            "id": str(form.id),
            "name": form.name,
            "description": form.description or "",
            "form_type": form.form_type,
            "fields": list(form.fields or []),
        },
    }


@router.post("/forms/{workspace_slug}/{form_id}/submit", status_code=status.HTTP_201_CREATED)
async def submit_public_form(
    workspace_slug: str,
    form_id: str,
    payload: PublicFormSubmitRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("public_form", f"{ip}:{workspace_slug}:{form_id}", max_requests=15, window_seconds=60)

    ws = await db.scalar(select(Workspace).where(Workspace.slug == workspace_slug))
    if not ws or not ws.is_active:
        raise HTTPException(status_code=404, detail="Workspace not found or inactive")
    fid = _parse_uuid(form_id, "form_id")
    form = await db.scalar(
        select(Form).where(Form.id == fid, Form.workspace_id == ws.id, Form.is_active == True)
    )
    if not form:
        raise HTTPException(status_code=404, detail="Form is not active or not found")

    cleaned_data = validate_form_submission_data(list(form.fields or []), payload.data)
    email_norm = payload.email.strip().lower()
    contact = await db.scalar(
        select(Contact).where(Contact.workspace_id == ws.id, Contact.email == email_norm)
    )
    if not contact:
        try:
            async with db.begin_nested():
                contact = Contact(
                    workspace_id=ws.id,
                    name=payload.name.strip(),
                    email=email_norm,
                    phone=(payload.phone or "").strip(),
                    source="form",
                    tags=["new"],
                )
                db.add(contact)
                await db.flush()
        except IntegrityError:
            contact = await db.scalar(
                select(Contact).where(Contact.workspace_id == ws.id, Contact.email == email_norm)
            )

    now = utc_now_naive()
    sub = FormSubmission(
        workspace_id=ws.id,
        form_id=form.id,
        contact_id=contact.id,
        status=FormStatus.completed,
        data=cleaned_data,
        submitted_at=now,
        due_at=now,
    )
    db.add(sub)
    await db.flush()
    await log_activity(
        db, ws.id, "form", "public_submitted",
        f"Form '{form.name}' submitted by {contact.name}.",
        actor_name=contact.name, entity_id=str(sub.id),
    )
    return {
        "submission_id": str(sub.id),
        "form_name": form.name,
        "status": "completed",
        "message": "Form submitted successfully. Thank you!",
    }


# ── Staff Invitation Lookup & Acceptance (P3) ──────────────────
class AcceptInviteRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    password: str = Field(..., min_length=6, max_length=72)


@router.get("/invitations/{token}")
async def get_invitation(token: str, db: AsyncSession = Depends(get_db)):
    th = hashlib.sha256(token.encode("utf-8")).hexdigest()
    inv = await db.scalar(select(StaffInvitation).where(StaffInvitation.token_hash == th))
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if inv.accepted_at is not None:
        raise HTTPException(status_code=400, detail="Invitation has already been accepted")
    if inv.expires_at < utc_now_naive():
        raise HTTPException(status_code=400, detail="Invitation has expired")
    ws = await db.scalar(select(Workspace).where(Workspace.id == inv.workspace_id))
    return {
        "name": inv.name,
        "email": inv.email,
        "role": inv.role,
        "title": inv.title,
        "workspace_name": ws.name if ws else "Workspace",
        "expires_at": inv.expires_at.isoformat(),
    }


@router.post("/invitations/{token}/accept", status_code=status.HTTP_201_CREATED)
async def accept_invitation(
    token: str,
    data: AcceptInviteRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    ip = get_client_ip(request)
    rate_limiter.check("invite_accept", ip, max_requests=10, window_seconds=60)

    th = hashlib.sha256(token.encode("utf-8")).hexdigest()
    inv = await db.scalar(select(StaffInvitation).where(StaffInvitation.token_hash == th))
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if inv.accepted_at is not None:
        raise HTTPException(status_code=400, detail="Invitation has already been accepted")
    if inv.expires_at < utc_now_naive():
        raise HTTPException(status_code=400, detail="Invitation has expired")

    existing_user = await db.scalar(select(User).where(User.email == inv.email))
    if existing_user:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    role_enum = UserRole.admin if inv.role == "admin" else UserRole.staff
    user = User(
        email=inv.email,
        hashed_pw=hash_password(data.password),
        full_name=(data.full_name or inv.name).strip(),
        role=role_enum,
        workspace_id=inv.workspace_id,
        permissions=list(inv.permissions or ["inbox", "bookings"]),
        token_version=0,
    )
    db.add(user)
    await db.flush()

    inv.accepted_at = utc_now_naive()
    if inv.staff_id:
        st = await db.scalar(select(Staff).where(Staff.id == inv.staff_id, Staff.workspace_id == inv.workspace_id))
        if st:
            st.user_id = user.id
            st.invite_status = "active"
            st.is_active = True

    ws = await db.scalar(select(Workspace).where(Workspace.id == inv.workspace_id))
    await log_activity(
        db, inv.workspace_id, "staff", "invite_accepted",
        f"{user.full_name} accepted invitation and joined as {role_enum.value}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(user.id),
    )
    access_token = create_access_token({
        "sub": str(user.id),
        "role": role_enum.value,
        "ws": str(inv.workspace_id),
        "tv": 0,
    })
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": serialize_user(user),
        "workspace": serialize_workspace(ws) if ws else None,
    }
