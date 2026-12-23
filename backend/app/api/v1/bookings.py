# app/api/v1/bookings.py
import asyncio
from datetime import date as dt_date, datetime, timedelta
import hashlib
from typing import Dict, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace, require_workspace_roles
from app.core.timezone_utils import workspace_day_bounds_utc
from app.models.models import (
    Booking,
    BookingStatus,
    Contact,
    Form,
    FormStatus,
    FormSubmission,
    Service,
    Staff,
    utcnow,
)
from app.schemas.schemas import BookingCreate, BookingStatusUpdate, BookingUpdate
from app.services.activity_service import log_activity
from app.services.automation_service import AutomationTrigger, fire_automation

router = APIRouter()


_SQLITE_WORKSPACE_LOCKS: Dict[str, asyncio.Lock] = {}


def _get_sqlite_ws_lock(workspace_id: uuid.UUID) -> asyncio.Lock:
    key = str(workspace_id)
    lock = _SQLITE_WORKSPACE_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _SQLITE_WORKSPACE_LOCKS[key] = lock
    return lock


async def acquire_booking_lock(db: AsyncSession, workspace_id: uuid.UUID) -> None:
    """
    Acquire a transaction-scoped serialization lock for booking mutations in a workspace.
    - PostgreSQL: pg_advisory_xact_lock(int64) derived deterministically from workspace_id.
      Works across concurrent app workers under PostgreSQL READ COMMITTED / REPEATABLE READ
      and serializes assigned + unassigned booking overlap checks without deadlocks.
    - SQLite: issues a no-op write UPDATE on the workspace row to acquire the RESERVED write lock
      before running overlap SELECTs.
    """
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "postgresql":
        digest = hashlib.sha256(f"booking_lock:{workspace_id}".encode("utf-8")).digest()
        lock_key = int.from_bytes(digest[:8], "big", signed=True)
        await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": lock_key})
    elif dialect == "sqlite":
        await db.execute(
            text("UPDATE workspaces SET updated_at = updated_at WHERE id = :wid"),
            {"wid": str(workspace_id)},
        )


def _parse_uuid(value: str, label: str = "ID") -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")


def _extract_booking_prefs(prefs: Optional[dict]) -> tuple[int, int]:
    """Return validated (slot_interval_min, buffer_min) guarded against malformed legacy values."""
    p = prefs or {}
    try:
        interval = int(p.get("slot_interval_min", 30))
    except (TypeError, ValueError):
        interval = 30
    try:
        buffer_min = int(p.get("buffer_min", 0))
    except (TypeError, ValueError):
        buffer_min = 0
    interval = max(5, min(240, interval))
    buffer_min = max(0, min(120, buffer_min))
    return interval, buffer_min


def _parse_hhmm(value: str) -> Optional[tuple[int, int]]:
    if not isinstance(value, str) or ":" not in value:
        return None
    parts = value.split(":")
    if len(parts) != 2:
        return None
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h, m


def normalize_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.replace(tzinfo=None)
    return dt


async def check_overlap(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    start_at: datetime,
    end_at: datetime,
    *,
    staff_id: Optional[uuid.UUID] = None,
    exclude_booking_id: Optional[uuid.UUID] = None,
    buffer_min: int = 0,
) -> bool:
    """
    Return True if an active booking overlaps [start_at - buffer, end_at + buffer).
    - When staff_id is specified: conflicts with active bookings for that staff member
      OR unassigned bookings (staff_id IS NULL) in the same workspace.
    - When staff_id is None: conflicts with any active booking in the workspace.
    """
    buf = timedelta(minutes=max(0, min(120, int(buffer_min or 0))))
    window_start = start_at - buf
    window_end = end_at + buf
    conditions = [
        Booking.workspace_id == workspace_id,
        Booking.status.notin_([BookingStatus.cancelled, BookingStatus.no_show]),
        Booking.scheduled_at < window_end,
        Booking.end_at > window_start,
    ]
    if staff_id is not None:
        conditions.append(or_(Booking.staff_id == staff_id, Booking.staff_id.is_(None)))
    if exclude_booking_id is not None:
        conditions.append(Booking.id != exclude_booking_id)
    conflict = await db.scalar(select(Booking.id).where(and_(*conditions)))
    return conflict is not None


def compute_available_slots(
    target_date: dt_date,
    duration_min: int,
    operating_hours: dict,
    existing_bookings: list[Booking],
    slot_interval_min: int = 30,
    buffer_min: int = 0,
) -> tuple[list[str], list[str]]:
    weekday_key = str(target_date.weekday())  # 0=Mon..6=Sun
    day_cfg = (operating_hours or {}).get(weekday_key)
    if day_cfg is None:
        day_cfg = {"enabled": target_date.weekday() < 5, "open": "09:00", "close": "17:00"}
    if not day_cfg.get("enabled", True):
        return [], []

    open_hm = _parse_hhmm(day_cfg.get("open", "09:00"))
    close_hm = _parse_hhmm(day_cfg.get("close", "17:00"))
    if not open_hm or not close_hm or duration_min <= 0:
        return [], []

    safe_interval = max(5, min(240, int(slot_interval_min or 30)))
    buf = timedelta(minutes=max(0, min(120, int(buffer_min or 0))))

    cursor = datetime.combine(target_date, datetime.min.time()).replace(hour=open_hm[0], minute=open_hm[1])
    day_end = datetime.combine(target_date, datetime.min.time()).replace(hour=close_hm[0], minute=close_hm[1])
    if cursor >= day_end:
        return [], []

    available, unavailable = [], []
    while cursor + timedelta(minutes=duration_min) <= day_end:
        slot_end = cursor + timedelta(minutes=duration_min)
        label = cursor.strftime("%H:%M")
        overlaps = any(
            (b.scheduled_at - buf) < slot_end and (b.end_at + buf) > cursor
            for b in existing_bookings
        )
        if overlaps:
            unavailable.append(label)
        else:
            available.append(label)
        cursor += timedelta(minutes=safe_interval)
    return available, unavailable


def serialize_booking(b: Booking, contact: Optional[Contact], service: Optional[Service], staff: Optional[Staff]) -> dict:
    return {
        "id": str(b.id),
        "workspace_id": str(b.workspace_id),
        "contact_id": str(b.contact_id),
        "contact_name": contact.name if contact else "Unknown",
        "contact_email": contact.email if contact else "",
        "contact_phone": contact.phone if contact else "",
        "service_id": str(b.service_id),
        "service_name": service.name if service else "Service",
        "service_location": service.location if service else "Office",
        "staff_id": str(b.staff_id) if b.staff_id else None,
        "staff_name": staff.name if staff else "Unassigned",
        "scheduled_at": b.scheduled_at.isoformat(),
        "end_at": b.end_at.isoformat(),
        "duration_min": b.duration_min,
        "price": float(b.price or 0),
        "status": b.status.value if hasattr(b.status, "value") else str(b.status),
        "notes": b.notes or "",
        "source": b.source or "internal",
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


@router.get("")
async def list_bookings(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None),
    date: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    stmt = (
        select(Booking, Contact, Service, Staff)
        .join(Contact, Booking.contact_id == Contact.id)
        .join(Service, Booking.service_id == Service.id)
        .outerjoin(Staff, Booking.staff_id == Staff.id)
        .where(Booking.workspace_id == ws.id)
    )
    if status_filter and status_filter != "all":
        try:
            stmt = stmt.where(Booking.status == BookingStatus(status_filter))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid booking status filter")
    if date:
        try:
            target = dt_date.fromisoformat(date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format (expected YYYY-MM-DD)")
        start_dt, end_dt = workspace_day_bounds_utc(target, ws.timezone)
        stmt = stmt.where(Booking.scheduled_at >= start_dt, Booking.scheduled_at < end_dt)
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(or_(Contact.name.ilike(pat), Service.name.ilike(pat), Booking.notes.ilike(pat)))

    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (
        await db.execute(stmt.order_by(desc(Booking.scheduled_at)).offset(offset).limit(ps))
    ).all()
    items = [serialize_booking(b, c, s, st) for b, c, s, st in rows]
    return {"bookings": items, "total": int(total), "pagination": pagination_meta(int(total), p, ps)}


@router.get("/availability")
async def get_availability(
    service_id: str,
    date: str,
    staff_id: Optional[str] = None,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    sid = _parse_uuid(service_id, "service_id")
    staff_uuid = _parse_uuid(staff_id, "staff_id") if staff_id else None
    try:
        target = dt_date.fromisoformat(date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (expected YYYY-MM-DD)")

    service = await db.scalar(select(Service).where(Service.id == sid, Service.workspace_id == ws.id))
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    if staff_uuid:
        staff = await db.scalar(select(Staff).where(Staff.id == staff_uuid, Staff.workspace_id == ws.id))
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
    if staff_uuid:
        conds.append(Booking.staff_id == staff_uuid)
    existing = list((await db.scalars(select(Booking).where(and_(*conds)))).all())
    available, unavailable = compute_available_slots(
        target, service.duration_min, ws.operating_hours or {}, existing, interval, buffer_min
    )
    return {
        "date": date,
        "service_id": service_id,
        "duration_min": service.duration_min,
        "buffer_min": buffer_min,
        "available_slots": available,
        "unavailable_slots": unavailable,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_booking(
    data: BookingCreate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        service_id = uuid.UUID(data.service_id)
        contact_id = uuid.UUID(data.contact_id)
        staff_uuid = uuid.UUID(data.staff_id) if data.staff_id else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID in booking request")

    service = await db.scalar(select(Service).where(Service.id == service_id, Service.workspace_id == ws.id))
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    contact = await db.scalar(select(Contact).where(Contact.id == contact_id, Contact.workspace_id == ws.id))
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    staff = None
    if staff_uuid:
        staff = await db.scalar(select(Staff).where(Staff.id == staff_uuid, Staff.workspace_id == ws.id))
        if not staff:
            raise HTTPException(status_code=404, detail="Staff member not found")

    start_at = normalize_naive(data.scheduled_at)
    end_at = start_at + timedelta(minutes=service.duration_min)

    _, buffer_min = _extract_booking_prefs(ws.booking_preferences)
    await acquire_booking_lock(db, ws.id)
    if await check_overlap(db, ws.id, start_at, end_at, staff_id=staff_uuid, buffer_min=buffer_min):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This time slot overlaps with an existing active booking.",
        )

    auto_confirm = bool((ws.booking_preferences or {}).get("auto_confirm", False))
    initial_status = BookingStatus.confirmed if auto_confirm else BookingStatus.pending
    if data.status:
        try:
            initial_status = BookingStatus(data.status)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid initial status")

    booking = Booking(
        workspace_id=ws.id,
        service_id=service.id,
        contact_id=contact.id,
        staff_id=staff.id if staff else None,
        scheduled_at=start_at,
        end_at=end_at,
        duration_min=service.duration_min,
        price=service.price,
        status=initial_status,
        notes=data.notes or "",
        source="internal",
    )
    db.add(booking)
    await db.flush()

    # Auto-create pending FormSubmissions for active post-booking forms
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
            "date": start_at.strftime("%Y-%m-%d"),
            "time": start_at.strftime("%H:%M"),
            "location": service.location or "Office",
            "duration": service.duration_min,
            "workspace_name": ws.name,
        },
    )
    await log_activity(
        db, ws.id, "booking", "created",
        f"Booked '{service.name}' for {contact.name} on {start_at.strftime('%b %d at %H:%M')}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(booking.id),
    )
    return {**serialize_booking(booking, contact, service, staff), "automation_results": auto_results}


@router.patch("/{booking_id}")
async def update_booking(
    booking_id: str,
    data: BookingUpdate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    bid = _parse_uuid(booking_id, "booking ID")
    booking = await db.scalar(select(Booking).where(Booking.id == bid, Booking.workspace_id == ws.id))
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    new_service_id = _parse_uuid(data.service_id, "service_id") if data.service_id else booking.service_id
    if "staff_id" in data.model_fields_set:
        new_staff_id = _parse_uuid(data.staff_id, "staff_id") if data.staff_id else None
    else:
        new_staff_id = booking.staff_id
    new_start = normalize_naive(data.scheduled_at) if data.scheduled_at else booking.scheduled_at

    service = await db.scalar(select(Service).where(Service.id == new_service_id, Service.workspace_id == ws.id))
    if not service:
        raise HTTPException(status_code=404, detail="Service not found")
    if new_staff_id is not None:
        staff_obj = await db.scalar(select(Staff).where(Staff.id == new_staff_id, Staff.workspace_id == ws.id))
        if not staff_obj:
            raise HTTPException(status_code=404, detail="Staff member not found in this workspace")
    new_end = new_start + timedelta(minutes=service.duration_min)

    if data.status is not None:
        try:
            new_status = BookingStatus(data.status)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid booking status")
    else:
        new_status = booking.status

    _, buffer_min = _extract_booking_prefs(ws.booking_preferences)
    if data.scheduled_at or data.service_id or ("staff_id" in data.model_fields_set):
        await acquire_booking_lock(db, ws.id)
        if await check_overlap(
            db, ws.id, new_start, new_end,
            staff_id=new_staff_id, exclude_booking_id=bid, buffer_min=buffer_min,
        ):
            raise HTTPException(status_code=409, detail="Updated time overlaps with an existing active booking.")

    booking.service_id = new_service_id
    booking.staff_id = new_staff_id
    booking.scheduled_at = new_start
    booking.end_at = new_end
    booking.duration_min = service.duration_min
    booking.price = service.price
    if data.notes is not None:
        booking.notes = data.notes
    booking.status = new_status
    booking.updated_at = utcnow()
    await db.flush()

    contact = await db.scalar(select(Contact).where(Contact.id == booking.contact_id))
    staff = await db.scalar(select(Staff).where(Staff.id == booking.staff_id)) if booking.staff_id else None
    await log_activity(
        db, ws.id, "booking", "updated",
        f"Updated booking for {contact.name if contact else 'customer'}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(booking.id),
    )
    return serialize_booking(booking, contact, service, staff)


@router.patch("/{booking_id}/status")
async def update_booking_status(
    booking_id: str,
    data: BookingStatusUpdate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        bid = uuid.UUID(booking_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid booking ID")
    booking = await db.scalar(select(Booking).where(Booking.id == bid, Booking.workspace_id == ws.id))
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    old_status = booking.status.value if hasattr(booking.status, "value") else str(booking.status)
    booking.status = BookingStatus(data.status)
    booking.updated_at = utcnow()

    contact = await db.scalar(select(Contact).where(Contact.id == booking.contact_id))
    service = await db.scalar(select(Service).where(Service.id == booking.service_id))
    staff = await db.scalar(select(Staff).where(Staff.id == booking.staff_id)) if booking.staff_id else None

    if contact and service and data.status != old_status:
        trigger_map = {
            "confirmed": AutomationTrigger.BOOKING_CONFIRMED,
            "cancelled": AutomationTrigger.BOOKING_CANCELLED,
            "completed": AutomationTrigger.BOOKING_COMPLETED,
        }
        trig = trigger_map.get(data.status)
        if trig:
            await fire_automation(
                db,
                ws.id,
                trig,
                {
                    "contact_id": str(contact.id),
                    "booking_id": str(booking.id),
                    "idempotency_prefix": f"{trig.value}:{booking.id}",
                    "name": contact.name,
                    "email": contact.email,
                    "phone": contact.phone,
                    "service_name": service.name,
                    "date": booking.scheduled_at.strftime("%Y-%m-%d"),
                    "time": booking.scheduled_at.strftime("%H:%M"),
                    "location": service.location or "Office",
                    "duration": booking.duration_min,
                    "workspace_name": ws.name,
                },
            )

    await log_activity(
        db, ws.id, "booking", f"status_{data.status}",
        f"Booking for {contact.name if contact else 'customer'} marked {data.status.replace('_', ' ')}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(booking.id),
    )
    await db.flush()
    return serialize_booking(booking, contact, service, staff)


@router.delete("/{booking_id}")
async def delete_booking(
    booking_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        bid = uuid.UUID(booking_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid booking ID")
    booking = await db.scalar(select(Booking).where(Booking.id == bid, Booking.workspace_id == ws.id))
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    await db.delete(booking)
    await log_activity(
        db, ws.id, "booking", "deleted", f"Removed booking {booking_id[:8]}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=booking_id,
    )
    await db.flush()
    return {"deleted": True, "id": booking_id}
