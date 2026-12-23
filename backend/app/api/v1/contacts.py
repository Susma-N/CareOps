# app/api/v1/contacts.py
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace, require_workspace_roles
from app.models.models import Booking, Contact, Form, FormSubmission, Message, Service, utcnow
from app.schemas.schemas import ContactCreate, ContactUpdate
from app.services.activity_service import log_activity
from app.services.automation_service import AutomationTrigger, fire_automation

router = APIRouter()


def serialize_contact(c: Contact, booking_count: int = 0, message_count: int = 0, last_seen: Optional[str] = None) -> dict:
    return {
        "id": str(c.id),
        "name": c.name,
        "email": c.email or "",
        "phone": c.phone or "",
        "source": c.source or "manual",
        "tags": list(c.tags or []),
        "notes": c.notes or "",
        "automation_paused": bool(c.automation_paused),
        "bookings_count": booking_count,
        "messages_count": message_count,
        "last_activity": last_seen or (c.updated_at.isoformat() if c.updated_at else None),
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


@router.get("")
async def list_contacts(
    search: Optional[str] = Query(default=None),
    tag: Optional[str] = Query(default=None),
    source: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    stmt = select(Contact).where(Contact.workspace_id == ws.id)
    if search:
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Contact.name.ilike(pattern),
                Contact.email.ilike(pattern),
                Contact.phone.ilike(pattern),
            )
        )
    if source:
        stmt = stmt.where(Contact.source == source)

    contacts = (await db.scalars(stmt.order_by(desc(Contact.updated_at)))).all()
    if tag:
        tag_lower = tag.strip().lower()
        contacts = [c for c in contacts if any(str(t).lower() == tag_lower for t in (c.tags or []))]

    total = len(contacts)
    page_contacts = contacts[offset : offset + ps]
    page_ids = [c.id for c in page_contacts]

    booking_counts = {}
    msg_counts = {}
    if page_ids:
        booking_counts = dict(
            (
                await db.execute(
                    select(Booking.contact_id, func.count(Booking.id))
                    .where(Booking.workspace_id == ws.id, Booking.contact_id.in_(page_ids))
                    .group_by(Booking.contact_id)
                )
            ).all()
        )
        msg_counts = dict(
            (
                await db.execute(
                    select(Message.contact_id, func.count(Message.id))
                    .where(Message.workspace_id == ws.id, Message.contact_id.in_(page_ids))
                    .group_by(Message.contact_id)
                )
            ).all()
        )

    items = [
        serialize_contact(c, booking_counts.get(c.id, 0), msg_counts.get(c.id, 0))
        for c in page_contacts
    ]
    return {"contacts": items, "total": total, "pagination": pagination_meta(total, p, ps)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_contact(
    data: ContactCreate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    email_norm = (data.email or "").strip().lower()
    contact = Contact(
        workspace_id=ws.id,
        name=data.name.strip(),
        email=email_norm,
        phone=(data.phone or "").strip(),
        source=data.source or "manual",
        tags=[t.strip() for t in data.tags if t.strip()],
        notes=data.notes or "",
    )
    db.add(contact)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A contact with this email already exists in your workspace.",
        )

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
        db, ws.id, "contact", "created", f"Added contact '{contact.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(contact.id),
    )
    return {**serialize_contact(contact), "automation_results": auto_results}


@router.get("/{contact_id}")
async def get_contact(
    contact_id: str,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid contact ID")

    contact = await db.scalar(
        select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id)
    )
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    bookings_rows = (
        await db.execute(
            select(Booking, Service.name)
            .join(Service, Booking.service_id == Service.id)
            .where(Booking.contact_id == cid, Booking.workspace_id == ws.id)
            .order_by(desc(Booking.scheduled_at))
        )
    ).all()

    messages_rows = (
        await db.scalars(
            select(Message)
            .where(Message.contact_id == cid, Message.workspace_id == ws.id)
            .order_by(Message.sent_at.asc())
        )
    ).all()

    subs_rows = (
        await db.execute(
            select(FormSubmission, Form.name)
            .join(Form, FormSubmission.form_id == Form.id)
            .where(FormSubmission.contact_id == cid, FormSubmission.workspace_id == ws.id)
            .order_by(desc(FormSubmission.created_at))
        )
    ).all()

    return {
        **serialize_contact(contact, len(bookings_rows), len(messages_rows)),
        "bookings": [
            {
                "id": str(b.id),
                "service_name": svc_name,
                "scheduled_at": b.scheduled_at.isoformat(),
                "status": b.status.value if hasattr(b.status, "value") else str(b.status),
                "price": float(b.price or 0),
                "notes": b.notes or "",
            }
            for b, svc_name in bookings_rows
        ],
        "messages": [
            {
                "id": str(m.id),
                "direction": m.direction.value if hasattr(m.direction, "value") else str(m.direction),
                "channel": m.channel.value if hasattr(m.channel, "value") else str(m.channel),
                "content": m.content,
                "delivery_status": m.delivery_status,
                "sent_at": m.sent_at.isoformat(),
            }
            for m in messages_rows
        ],
        "forms": [
            {
                "id": str(fs.id),
                "form_name": form_name,
                "status": fs.status.value if hasattr(fs.status, "value") else str(fs.status),
                "submitted_at": fs.submitted_at.isoformat() if fs.submitted_at else None,
                "due_at": fs.due_at.isoformat() if fs.due_at else None,
            }
            for fs, form_name in subs_rows
        ],
    }


@router.patch("/{contact_id}")
async def update_contact(
    contact_id: str,
    data: ContactUpdate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid contact ID")
    contact = await db.scalar(
        select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id)
    )
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    for k, v in data.model_dump(exclude_unset=True).items():
        if k == "email" and v is not None:
            setattr(contact, k, v.strip().lower())
        elif k == "tags" and v is not None:
            setattr(contact, k, [t.strip() for t in v if t.strip()])
        else:
            setattr(contact, k, v)
    contact.updated_at = utcnow()
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another contact with this email already exists in your workspace.",
        )
    await log_activity(
        db, ws.id, "contact", "updated", f"Updated contact '{contact.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(contact.id),
    )
    return serialize_contact(contact)


@router.delete("/{contact_id}")
async def delete_contact(
    contact_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid contact ID")
    contact = await db.scalar(
        select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id)
    )
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    name = contact.name
    await db.delete(contact)
    await log_activity(
        db, ws.id, "contact", "deleted", f"Deleted contact '{name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=contact_id,
    )
    await db.flush()
    return {"deleted": True, "id": contact_id}
