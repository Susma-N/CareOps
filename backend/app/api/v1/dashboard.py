# app/api/v1/dashboard.py
from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace
from app.core.timezone_utils import utc_now_naive, workspace_day_bounds_utc, workspace_today
from app.models.models import (
    ActivityLog,
    Booking,
    BookingStatus,
    Contact,
    Form,
    FormStatus,
    FormSubmission,
    InventoryItem,
    Message,
    MessageDirection,
    Service,
)

router = APIRouter()


@router.get("")
async def get_dashboard(ctx=Depends(require_workspace), db: AsyncSession = Depends(get_db)):
    """Dynamic dashboard using SQL aggregations and workspace-timezone day bounds."""
    _, ws = ctx
    now = utc_now_naive()
    local_today = workspace_today(ws.timezone)
    today_start_utc, today_end_utc = workspace_day_bounds_utc(local_today, ws.timezone)
    week_ago = now - timedelta(days=7)

    # SQL aggregate over bookings (no full-table scan in Python!)
    bk_agg = (
        await db.execute(
            select(
                func.count(Booking.id).label("total"),
                func.coalesce(func.sum(case((Booking.status == BookingStatus.confirmed, 1), else_=0)), 0).label("confirmed"),
                func.coalesce(func.sum(case((Booking.status == BookingStatus.pending, 1), else_=0)), 0).label("pending"),
                func.coalesce(func.sum(case((Booking.status == BookingStatus.no_show, 1), else_=0)), 0).label("no_shows"),
                func.coalesce(
                    func.sum(
                        case(
                            (and_(Booking.status == BookingStatus.completed, Booking.scheduled_at >= week_ago), 1),
                            else_=0,
                        )
                    ),
                    0,
                ).label("completed_week"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(
                                    Booking.status.in_([BookingStatus.pending, BookingStatus.confirmed]),
                                    Booking.scheduled_at >= now,
                                ),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("upcoming"),
                func.coalesce(
                    func.sum(case((Booking.status == BookingStatus.completed, Booking.price), else_=0.0)),
                    0.0,
                ).label("rev_completed"),
                func.coalesce(
                    func.sum(
                        case(
                            (Booking.status.in_([BookingStatus.pending, BookingStatus.confirmed]), Booking.price),
                            else_=0.0,
                        )
                    ),
                    0.0,
                ).label("rev_projected"),
            ).where(Booking.workspace_id == ws.id)
        )
    ).one()

    # Only fetch today's schedule rows
    today_rows = (
        await db.execute(
            select(Booking, Contact.name, Service.name)
            .join(Contact, Booking.contact_id == Contact.id)
            .join(Service, Booking.service_id == Service.id)
            .where(
                Booking.workspace_id == ws.id,
                Booking.scheduled_at >= today_start_utc,
                Booking.scheduled_at < today_end_utc,
            )
            .order_by(Booking.scheduled_at.asc())
            .limit(25)
        )
    ).all()
    today_schedule = [
        {
            "id": str(b.id),
            "time": b.scheduled_at.strftime("%I:%M %p").lstrip("0"),
            "client": cname,
            "service": sname,
            "status": b.status.value if hasattr(b.status, "value") else str(b.status),
            "price": float(b.price or 0),
        }
        for b, cname, sname in today_rows
    ]

    # Contacts & Inbox counts
    total_contacts = await db.scalar(
        select(func.count(Contact.id)).where(Contact.workspace_id == ws.id)
    ) or 0
    new_contacts_today = await db.scalar(
        select(func.count(Contact.id)).where(
            Contact.workspace_id == ws.id,
            Contact.created_at >= today_start_utc,
            Contact.created_at < today_end_utc,
        )
    ) or 0
    unread_messages = await db.scalar(
        select(func.count(Message.id)).where(
            Message.workspace_id == ws.id,
            Message.direction == MessageDirection.inbound,
            Message.is_read == False,
        )
    ) or 0

    # Windowed recent conversations (max 4)
    ranked_msgs = (
        select(
            Message.contact_id.label("contact_id"),
            Message.content.label("content"),
            Message.channel.label("channel"),
            Message.sent_at.label("sent_at"),
            Message.direction.label("direction"),
            Message.is_read.label("is_read"),
            func.row_number()
            .over(partition_by=Message.contact_id, order_by=desc(Message.sent_at))
            .label("rn"),
        )
        .where(Message.workspace_id == ws.id)
        .subquery()
    )
    conv_rows = (
        await db.execute(
            select(
                ranked_msgs.c.contact_id,
                ranked_msgs.c.content,
                ranked_msgs.c.channel,
                ranked_msgs.c.sent_at,
                ranked_msgs.c.direction,
                ranked_msgs.c.is_read,
                Contact.name.label("contact_name"),
            )
            .join(Contact, Contact.id == ranked_msgs.c.contact_id)
            .where(ranked_msgs.c.rn == 1)
            .order_by(desc(ranked_msgs.c.sent_at))
            .limit(4)
        )
    ).all()
    recent_conversations = [
        {
            "contact_id": str(cid),
            "name": cname,
            "last": content,
            "channel": ch.value if hasattr(ch, "value") else str(ch),
            "sent_at": sent_at.isoformat(),
            "unread": direction == MessageDirection.inbound and not is_read,
        }
        for cid, content, ch, sent_at, direction, is_read, cname in conv_rows
    ]

    # SQL aggregate over form submissions
    form_agg = (
        await db.execute(
            select(
                func.count(FormSubmission.id).label("total"),
                func.coalesce(func.sum(case((FormSubmission.status == FormStatus.completed, 1), else_=0)), 0).label("completed"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                (FormSubmission.status == FormStatus.overdue)
                                | and_(FormSubmission.status == FormStatus.pending, FormSubmission.due_at < now),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("overdue"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(
                                    FormSubmission.status == FormStatus.pending,
                                    (FormSubmission.due_at.is_(None)) | (FormSubmission.due_at >= now),
                                ),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("pending"),
            ).where(FormSubmission.workspace_id == ws.id)
        )
    ).one()

    action_form_rows = (
        await db.execute(
            select(FormSubmission.id, FormSubmission.status, FormSubmission.due_at, Form.name, Contact.name)
            .join(Form, FormSubmission.form_id == Form.id)
            .join(Contact, FormSubmission.contact_id == Contact.id)
            .where(FormSubmission.workspace_id == ws.id, FormSubmission.status != FormStatus.completed)
            .order_by(FormSubmission.due_at.asc())
            .limit(5)
        )
    ).all()
    pending_forms_list = [
        {
            "id": str(fid),
            "client": cname,
            "form": fname,
            "status": (
                "overdue"
                if (st == FormStatus.overdue or (due is not None and due < now))
                else "pending"
            ),
        }
        for fid, st, due, fname, cname in action_form_rows
    ]

    # SQL aggregate + top 5 low-stock items for inventory
    total_inv_items = await db.scalar(
        select(func.count(InventoryItem.id)).where(InventoryItem.workspace_id == ws.id)
    ) or 0
    low_inv_rows = (
        await db.scalars(
            select(InventoryItem)
            .where(InventoryItem.workspace_id == ws.id, InventoryItem.quantity <= InventoryItem.low_threshold)
            .order_by(InventoryItem.quantity.asc())
        )
    ).all()
    low_items = []
    critical_count = 0
    for item in low_inv_rows:
        st = "critical" if (item.quantity <= 0 or item.quantity <= max(1, item.low_threshold // 2)) else "low"
        if st == "critical":
            critical_count += 1
        low_items.append({
            "id": str(item.id),
            "name": item.name,
            "qty": item.quantity,
            "threshold": item.low_threshold,
            "unit": item.unit,
            "status": st,
        })

    # Dynamic alerts
    alerts = []
    if unread_messages > 0:
        alerts.append({
            "type": "info",
            "severity": "high",
            "message": f"{unread_messages} unread customer message{'s' if unread_messages != 1 else ''} awaiting reply.",
            "action": "Open Inbox",
            "view": "inbox",
        })
    pending_count = int(bk_agg.pending)
    if pending_count > 0:
        alerts.append({
            "type": "warning",
            "severity": "medium",
            "message": f"{pending_count} booking{'s' if pending_count != 1 else ''} awaiting confirmation.",
            "action": "Review Bookings",
            "view": "bookings",
        })
    forms_overdue = int(form_agg.overdue)
    if forms_overdue > 0:
        alerts.append({
            "type": "error",
            "severity": "high",
            "message": f"{forms_overdue} intake form{'s are' if forms_overdue != 1 else ' is'} overdue.",
            "action": "Send Reminder",
            "view": "forms",
        })
    for li in low_items[:3]:
        alerts.append({
            "type": "error" if li["status"] == "critical" else "warning",
            "severity": li["status"],
            "message": f"{li['name']} is {li['status']} ({li['qty']} {li['unit']} remaining).",
            "action": "Restock Item",
            "view": "inventory",
        })

    activities = (
        await db.scalars(
            select(ActivityLog)
            .where(ActivityLog.workspace_id == ws.id)
            .order_by(desc(ActivityLog.created_at))
            .limit(10)
        )
    ).all()

    return {
        "date": local_today.isoformat(),
        "timezone": ws.timezone,
        "workspace_name": ws.name,
        "workspace_active": ws.is_active,
        "bookings": {
            "total": int(bk_agg.total),
            "today": len(today_schedule),
            "upcoming": int(bk_agg.upcoming),
            "confirmed": int(bk_agg.confirmed),
            "pending": pending_count,
            "completed_this_week": int(bk_agg.completed_week),
            "no_shows": int(bk_agg.no_shows),
        },
        "revenue": {
            "completed": round(float(bk_agg.rev_completed), 2),
            "projected": round(float(bk_agg.rev_projected), 2),
            "currency": (ws.booking_preferences or {}).get("currency", "USD"),
        },
        "contacts": {
            "total": int(total_contacts),
            "new_today": int(new_contacts_today),
            "unread_messages": int(unread_messages),
        },
        "forms": {
            "total": int(form_agg.total),
            "completed": int(form_agg.completed),
            "pending": int(form_agg.pending),
            "overdue": forms_overdue,
            "action_needed": pending_forms_list,
        },
        "inventory": {
            "total_items": int(total_inv_items),
            "low_stock_count": len(low_items),
            "critical_count": critical_count,
            "low_items": low_items[:5],
        },
        "alerts": alerts,
        "today_schedule": today_schedule,
        "recent_conversations": recent_conversations,
        "recent_activities": [
            {
                "id": str(a.id),
                "actor": a.actor_name,
                "entity_type": a.entity_type,
                "action": a.action,
                "summary": a.summary,
                "created_at": a.created_at.isoformat(),
            }
            for a in activities
        ],
    }


@router.get("/activities")
async def list_activities(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    total = await db.scalar(
        select(func.count(ActivityLog.id)).where(ActivityLog.workspace_id == ws.id)
    ) or 0
    rows = (
        await db.scalars(
            select(ActivityLog)
            .where(ActivityLog.workspace_id == ws.id)
            .order_by(desc(ActivityLog.created_at))
            .offset(offset)
            .limit(ps)
        )
    ).all()
    return {
        "activities": [
            {
                "id": str(a.id),
                "actor": a.actor_name,
                "entity_type": a.entity_type,
                "action": a.action,
                "summary": a.summary,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ],
        "pagination": pagination_meta(int(total), p, ps),
    }
