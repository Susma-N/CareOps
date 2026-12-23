# app/api/v1/forms.py
from datetime import datetime, timedelta
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace, require_workspace_roles
from app.models.models import Booking, Contact, Form, FormStatus, FormSubmission, utcnow
from app.schemas.schemas import (
    FormCreate,
    FormSubmissionCreate,
    FormSubmissionUpdate,
    FormUpdate,
)
from app.services.activity_service import log_activity
from app.services.automation_service import AutomationTrigger, fire_automation

router = APIRouter()


def serialize_form(f: Form, sub_count: int = 0) -> dict:
    return {
        "id": str(f.id),
        "name": f.name,
        "description": f.description or "",
        "form_type": f.form_type or "intake",
        "fields": list(f.fields or []),
        "file_url": f.file_url,
        "is_required": bool(f.is_required),
        "send_on_booking": bool(f.send_on_booking),
        "is_active": bool(f.is_active),
        "submissions_count": sub_count,
        "created_at": f.created_at.isoformat() if f.created_at else None,
    }


def serialize_submission(fs: FormSubmission, form_name: str, contact_name: str, contact_email: str) -> dict:
    status_val = fs.status.value if hasattr(fs.status, "value") else str(fs.status)
    # Mark overdue dynamically in response if past due_at and still pending
    if status_val == "pending" and fs.due_at and fs.due_at < utcnow():
        status_val = "overdue"
    return {
        "id": str(fs.id),
        "form_id": str(fs.form_id),
        "form_name": form_name,
        "contact_id": str(fs.contact_id),
        "contact_name": contact_name,
        "contact_email": contact_email,
        "booking_id": str(fs.booking_id) if fs.booking_id else None,
        "status": status_val,
        "data": fs.data or {},
        "reminder_count": fs.reminder_count or 0,
        "last_reminded_at": fs.last_reminded_at.isoformat() if fs.last_reminded_at else None,
        "due_at": fs.due_at.isoformat() if fs.due_at else None,
        "submitted_at": fs.submitted_at.isoformat() if fs.submitted_at else None,
        "created_at": fs.created_at.isoformat() if fs.created_at else None,
    }


def validate_form_submission_data(fields: list, submitted_data: dict) -> dict:
    """Validate submitted JSON data against form field definitions server-side."""
    if not isinstance(submitted_data, dict):
        raise HTTPException(status_code=400, detail="Submission data must be a JSON object")
    if not fields:
        return submitted_data

    cleaned = {}
    for fdef in fields:
        if not isinstance(fdef, dict):
            continue
        key = str(fdef.get("key") or "").strip()
        if not key:
            continue
        label = fdef.get("label") or key
        ftype = (fdef.get("type") or "text").lower()
        required = bool(fdef.get("required", False))
        val = submitted_data.get(key)

        if required and (val is None or (isinstance(val, str) and not val.strip()) or (ftype == "checkbox" and val is not True)):
            raise HTTPException(status_code=422, detail=f"Field '{label}' is required")

        if val is None or (isinstance(val, str) and val == ""):
            cleaned[key] = "" if ftype != "checkbox" else False
            continue

        if ftype == "email" and (not isinstance(val, str) or "@" not in val or "." not in val.split("@")[-1]):
            raise HTTPException(status_code=422, detail=f"Field '{label}' must be a valid email address")
        if ftype == "number":
            try:
                val = float(val)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail=f"Field '{label}' must be a number")
        if ftype == "checkbox":
            val = bool(val)
        if ftype == "select":
            options = [str(o) for o in (fdef.get("options") or [])]
            if options and str(val) not in options:
                raise HTTPException(status_code=422, detail=f"Field '{label}' must be one of {options}")
        cleaned[key] = val
    return cleaned


@router.get("")
async def list_forms(
    include_inactive: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    stmt = select(Form).where(Form.workspace_id == ws.id)
    if not include_inactive:
        stmt = stmt.where(Form.is_active == True)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    forms = (await db.scalars(stmt.order_by(desc(Form.created_at)).offset(offset).limit(ps))).all()
    form_ids = [f.id for f in forms]
    counts = {}
    if form_ids:
        counts = dict(
            (
                await db.execute(
                    select(FormSubmission.form_id, func.count(FormSubmission.id))
                    .where(FormSubmission.workspace_id == ws.id, FormSubmission.form_id.in_(form_ids))
                    .group_by(FormSubmission.form_id)
                )
            ).all()
        )
    return {
        "forms": [serialize_form(f, counts.get(f.id, 0)) for f in forms],
        "total": int(total),
        "pagination": pagination_meta(int(total), p, ps),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_form(
    data: FormCreate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    form = Form(workspace_id=ws.id, **data.model_dump())
    db.add(form)
    await db.flush()
    await log_activity(
        db, ws.id, "form", "created", f"Created form template '{form.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(form.id),
    )
    return serialize_form(form, 0)


@router.patch("/{form_id}")
async def update_form(
    form_id: str,
    data: FormUpdate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        fid = uuid.UUID(form_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid form ID")
    form = await db.scalar(select(Form).where(Form.id == fid, Form.workspace_id == ws.id))
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(form, k, v)
    form.updated_at = utcnow()
    await db.flush()
    return serialize_form(form)


@router.delete("/{form_id}")
async def delete_form(
    form_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        fid = uuid.UUID(form_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid form ID")
    form = await db.scalar(select(Form).where(Form.id == fid, Form.workspace_id == ws.id))
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    # Soft delete so historical submissions remain intact
    form.is_active = False
    form.send_on_booking = False
    form.updated_at = utcnow()
    await log_activity(
        db, ws.id, "form", "archived", f"Archived form template '{form.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(form.id),
    )
    await db.flush()
    return {"deleted": True, "soft_deleted": True, "id": form_id}


@router.get("/submissions")
async def list_submissions(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    rows = (
        await db.execute(
            select(FormSubmission, Form.name, Contact.name, Contact.email)
            .join(Form, FormSubmission.form_id == Form.id)
            .join(Contact, FormSubmission.contact_id == Contact.id)
            .where(FormSubmission.workspace_id == ws.id)
            .order_by(desc(FormSubmission.created_at))
        )
    ).all()
    items = [serialize_submission(fs, fname, cname, cemail) for fs, fname, cname, cemail in rows]
    summary = {
        "completed": sum(1 for x in items if x["status"] == "completed"),
        "pending": sum(1 for x in items if x["status"] == "pending"),
        "overdue": sum(1 for x in items if x["status"] == "overdue"),
    }
    if status_filter and status_filter != "all":
        items = [x for x in items if x["status"] == status_filter]
    total = len(items)
    return {
        "submissions": items[offset : offset + ps],
        "total": total,
        "summary": summary,
        "pagination": pagination_meta(total, p, ps),
    }


@router.post("/submissions", status_code=status.HTTP_201_CREATED)
async def create_submission(
    data: FormSubmissionCreate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        fid = uuid.UUID(data.form_id)
        cid = uuid.UUID(data.contact_id)
        bid = uuid.UUID(data.booking_id) if data.booking_id else None
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID in submission")

    form = await db.scalar(
        select(Form).where(Form.id == fid, Form.workspace_id == ws.id, Form.is_active == True)
    )
    if not form:
        raise HTTPException(status_code=404, detail="Active form not found")
    contact = await db.scalar(select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id))
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")
    if bid is not None:
        booking = await db.scalar(
            select(Booking).where(Booking.id == bid, Booking.workspace_id == ws.id)
        )
        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found in this workspace")

    sub_status = FormStatus(data.status)
    due = data.due_at.replace(tzinfo=None) if (data.due_at and data.due_at.tzinfo) else (data.due_at or (utcnow() + timedelta(days=3)))
    sub = FormSubmission(
        workspace_id=ws.id,
        form_id=fid,
        contact_id=cid,
        booking_id=bid,
        status=sub_status,
        data=data.data,
        due_at=due,
        submitted_at=utcnow() if sub_status == FormStatus.completed else None,
    )
    db.add(sub)
    await db.flush()
    await log_activity(
        db, ws.id, "form", "assigned",
        f"Assigned '{form.name}' to {contact.name}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(sub.id),
    )
    return serialize_submission(sub, form.name, contact.name, contact.email or "")


@router.patch("/submissions/{sub_id}")
async def update_submission(
    sub_id: str,
    data: FormSubmissionUpdate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        sid = uuid.UUID(sub_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid submission ID")
    sub = await db.scalar(
        select(FormSubmission).where(FormSubmission.id == sid, FormSubmission.workspace_id == ws.id)
    )
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")
    if data.data is not None:
        sub.data = data.data
    if data.status is not None:
        sub.status = FormStatus(data.status)
        if data.status == "completed" and not sub.submitted_at:
            sub.submitted_at = utcnow()
    sub.updated_at = utcnow()
    await db.flush()
    form = await db.scalar(select(Form).where(Form.id == sub.form_id))
    contact = await db.scalar(select(Contact).where(Contact.id == sub.contact_id))
    return serialize_submission(
        sub, form.name if form else "Form", contact.name if contact else "Contact", contact.email if contact else ""
    )


@router.post("/submissions/{sub_id}/remind")
async def remind_submission(
    sub_id: str,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        sid = uuid.UUID(sub_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid submission ID")
    sub = await db.scalar(
        select(FormSubmission).where(FormSubmission.id == sid, FormSubmission.workspace_id == ws.id)
    )
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")

    form = await db.scalar(select(Form).where(Form.id == sub.form_id))
    contact = await db.scalar(select(Contact).where(Contact.id == sub.contact_id))

    sub.reminder_count = (sub.reminder_count or 0) + 1
    sub.last_reminded_at = utcnow()
    await db.flush()

    results = await fire_automation(
        db,
        ws.id,
        AutomationTrigger.FORM_OVERDUE,
        {
            "contact_id": str(contact.id) if contact else "",
            "name": contact.name if contact else "Customer",
            "email": contact.email if contact else "",
            "phone": contact.phone if contact else "",
            "form_name": form.name if form else "Intake Form",
            "workspace_name": ws.name,
        },
    )
    await log_activity(
        db, ws.id, "form", "reminder_sent",
        f"Triggered form reminder for {contact.name if contact else 'customer'} ({form.name if form else 'Form'}).",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(sub.id),
    )
    return {
        "reminder_triggered": True,
        "reminder_count": sub.reminder_count,
        "automation_results": results,
    }
