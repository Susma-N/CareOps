# app/api/v1/inbox.py
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.encryption import DecryptionError, EncryptionConfigurationError, decrypt_config
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace
from app.integrations.providers import generate_ai_reply_suggestion
from app.models.models import (
    Contact,
    Integration,
    Message,
    MessageChannel,
    MessageDirection,
    utcnow,
)
from app.schemas.schemas import AISuggestRequest, SendMessageRequest
from app.services.activity_service import log_activity
from app.services.automation_service import AutomationTrigger, fire_automation
from app.services.outbox_service import enqueue_outbox_event

router = APIRouter()


@router.get("/conversations")
async def list_conversations(
    search: Optional[str] = Query(default=None),
    channel: Optional[str] = Query(default=None),
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    """Optimized conversation list using SQL window functions (eliminates N+1 queries)."""
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)

    # Ranked latest message per contact in a single SQL query
    ranked = (
        select(
            Message.contact_id.label("contact_id"),
            Message.content.label("last_message"),
            Message.direction.label("last_direction"),
            Message.channel.label("channel"),
            Message.sent_at.label("last_sent_at"),
            func.row_number()
            .over(partition_by=Message.contact_id, order_by=desc(Message.sent_at))
            .label("rn"),
        )
        .where(Message.workspace_id == ws.id)
        .subquery()
    )

    msg_counts_sq = (
        select(
            Message.contact_id.label("contact_id"),
            func.count(Message.id).label("total_messages"),
        )
        .where(Message.workspace_id == ws.id)
        .group_by(Message.contact_id)
        .subquery()
    )

    unread_sq = (
        select(
            Message.contact_id.label("contact_id"),
            func.count(Message.id).label("unread_count"),
        )
        .where(
            Message.workspace_id == ws.id,
            Message.direction == MessageDirection.inbound,
            Message.is_read == False,
        )
        .group_by(Message.contact_id)
        .subquery()
    )

    base_q = (
        select(
            Contact,
            ranked.c.last_message,
            ranked.c.last_direction,
            ranked.c.channel,
            ranked.c.last_sent_at,
            func.coalesce(unread_sq.c.unread_count, 0).label("unread_count"),
            func.coalesce(msg_counts_sq.c.total_messages, 0).label("total_messages"),
        )
        .join(ranked, (ranked.c.contact_id == Contact.id) & (ranked.c.rn == 1))
        .outerjoin(unread_sq, unread_sq.c.contact_id == Contact.id)
        .outerjoin(msg_counts_sq, msg_counts_sq.c.contact_id == Contact.id)
        .where(Contact.workspace_id == ws.id)
    )

    if search:
        pat = f"%{search.strip()}%"
        base_q = base_q.where(Contact.name.ilike(pat) | Contact.email.ilike(pat))
    if channel and channel != "all":
        try:
            base_q = base_q.where(ranked.c.channel == MessageChannel(channel))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid channel filter")
    if unread_only:
        base_q = base_q.where(func.coalesce(unread_sq.c.unread_count, 0) > 0)

    total_unread = await db.scalar(
        select(func.count(Message.id)).where(
            Message.workspace_id == ws.id,
            Message.direction == MessageDirection.inbound,
            Message.is_read == False,
        )
    ) or 0

    total = await db.scalar(select(func.count()).select_from(base_q.subquery())) or 0
    rows = (
        await db.execute(
            base_q.order_by(desc(ranked.c.last_sent_at)).offset(offset).limit(ps)
        )
    ).all()

    conversations = [
        {
            "contact_id": str(c.id),
            "contact_name": c.name,
            "contact_email": c.email or "",
            "contact_phone": c.phone or "",
            "automation_paused": bool(c.automation_paused),
            "last_message": last_msg,
            "last_direction": last_dir.value if hasattr(last_dir, "value") else str(last_dir),
            "last_sent_at": last_sent.isoformat(),
            "channel": ch.value if hasattr(ch, "value") else str(ch),
            "unread_count": int(unread_cnt),
            "total_messages": int(total_msgs),
        }
        for c, last_msg, last_dir, ch, last_sent, unread_cnt, total_msgs in rows
    ]
    return {
        "conversations": conversations,
        "unread_count": int(total_unread),
        "total": int(total),
        "pagination": pagination_meta(int(total), p, ps),
    }


@router.get("/conversations/{contact_id}/messages")
async def get_messages(
    contact_id: str,
    mark_read: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    try:
        cid = uuid.UUID(contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid contact ID")

    contact = await db.scalar(select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id))
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    if mark_read:
        await db.execute(
            update(Message)
            .where(
                Message.workspace_id == ws.id,
                Message.contact_id == cid,
                Message.direction == MessageDirection.inbound,
                Message.is_read == False,
            )
            .values(is_read=True)
        )
        await db.flush()

    total = await db.scalar(
        select(func.count(Message.id)).where(Message.workspace_id == ws.id, Message.contact_id == cid)
    ) or 0
    msgs = (
        await db.scalars(
            select(Message)
            .where(Message.workspace_id == ws.id, Message.contact_id == cid)
            .order_by(Message.sent_at.asc())
            .offset(offset)
            .limit(ps)
        )
    ).all()

    return {
        "contact": {
            "id": str(contact.id),
            "name": contact.name,
            "email": contact.email or "",
            "phone": contact.phone or "",
            "source": contact.source,
            "tags": list(contact.tags or []),
            "automation_paused": bool(contact.automation_paused),
        },
        "messages": [
            {
                "id": str(m.id),
                "direction": m.direction.value if hasattr(m.direction, "value") else str(m.direction),
                "channel": m.channel.value if hasattr(m.channel, "value") else str(m.channel),
                "subject": m.subject,
                "content": m.content,
                "delivery_status": m.delivery_status,
                "is_automated": m.is_automated,
                "is_read": m.is_read,
                "sent_at": m.sent_at.isoformat(),
            }
            for m in msgs
        ],
        "pagination": pagination_meta(int(total), p, ps),
    }


async def _channel_ready(db: AsyncSession, workspace_id: uuid.UUID, channel: str) -> bool:
    if channel == "email" and settings.email_configured:
        return True
    if channel == "sms" and settings.sms_configured:
        return True
    row = await db.scalar(
        select(Integration.id).where(
            Integration.workspace_id == workspace_id,
            Integration.type == channel,
            Integration.is_active == True,
            Integration.is_configured == True,
        )
    )
    return row is not None


@router.post("/messages", status_code=status.HTTP_201_CREATED)
async def send_message(
    data: SendMessageRequest,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    """Persist outbound message and enqueue external delivery via transactional outbox."""
    user, ws = ctx
    try:
        cid = uuid.UUID(data.contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid contact ID")

    contact = await db.scalar(select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id))
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    delivery_status = "stored"
    delivery_detail = "Message recorded in inbox."
    enqueue_type = None
    recipient = None

    if data.direction == "outbound":
        if data.channel == "email":
            if not contact.email:
                delivery_status = "unconfigured"
                delivery_detail = "Recipient missing email address; saved locally in thread."
            elif await _channel_ready(db, ws.id, "email"):
                delivery_status = "queued"
                delivery_detail = "Queued in transactional outbox for SendGrid delivery."
                enqueue_type = "send_email"
                recipient = contact.email
            else:
                delivery_status = "unconfigured"
                delivery_detail = "Email integration not configured. Saved locally in thread."
        elif data.channel == "sms":
            if not contact.phone:
                delivery_status = "unconfigured"
                delivery_detail = "Recipient missing phone number; saved locally in thread."
            elif await _channel_ready(db, ws.id, "sms"):
                delivery_status = "queued"
                delivery_detail = "Queued in transactional outbox for Twilio delivery."
                enqueue_type = "send_sms"
                recipient = contact.phone
            else:
                delivery_status = "unconfigured"
                delivery_detail = "SMS integration not configured. Saved locally in thread."

    msg = Message(
        workspace_id=ws.id,
        contact_id=contact.id,
        sender_user_id=user.id if data.direction == "outbound" else None,
        direction=MessageDirection(data.direction),
        channel=MessageChannel(data.channel),
        subject=data.subject,
        content=data.content.strip(),
        delivery_status=delivery_status,
        is_automated=False,
        is_read=data.direction == "outbound",
        sent_at=utcnow(),
    )
    db.add(msg)
    contact.updated_at = utcnow()
    await db.flush()

    if enqueue_type and recipient:
        await enqueue_outbox_event(
            db,
            ws.id,
            enqueue_type,
            f"message:{msg.id}",
            {
                "to": recipient,
                "subject": data.subject or f"Message from {ws.name}",
                "body": msg.content,
                "from_name": ws.name,
                "message_id": str(msg.id),
            },
        )

    automation_results = []
    if data.direction == "outbound":
        automation_results = await fire_automation(
            db,
            ws.id,
            AutomationTrigger.STAFF_REPLIED,
            {"contact_id": str(contact.id), "contact_name": contact.name, "idempotency_prefix": f"staff_reply:{msg.id}"},
        )
        await log_activity(
            db, ws.id, "message", "sent",
            f"Recorded {data.channel} message to {contact.name} ({delivery_status}).",
            actor_id=user.id, actor_name=user.full_name, entity_id=str(msg.id),
        )

    return {
        "id": str(msg.id),
        "direction": data.direction,
        "channel": data.channel,
        "content": msg.content,
        "delivery_status": delivery_status,
        "delivery_detail": delivery_detail,
        "automation_paused": bool(contact.automation_paused),
        "automation_results": automation_results,
        "sent_at": msg.sent_at.isoformat(),
    }


@router.post("/ai-suggest")
async def ai_suggest(
    data: AISuggestRequest,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        cid = uuid.UUID(data.contact_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid contact ID")

    contact = await db.scalar(select(Contact).where(Contact.id == cid, Contact.workspace_id == ws.id))
    if not contact:
        raise HTTPException(status_code=404, detail="Contact not found")

    msgs = (
        await db.scalars(
            select(Message)
            .where(Message.workspace_id == ws.id, Message.contact_id == cid)
            .order_by(desc(Message.sent_at))
            .limit(10)
        )
    ).all()
    msgs = list(reversed(msgs))

    integ = await db.scalar(
        select(Integration).where(
            Integration.workspace_id == ws.id, Integration.type == "ai", Integration.is_active == True
        )
    )
    cfg = {}
    if integ and isinstance(integ.config, dict):
        try:
            cfg = decrypt_config(integ.config)
        except (DecryptionError, EncryptionConfigurationError) as exc:
            raise HTTPException(status_code=503, detail=str(exc))
    history = [
        {"direction": m.direction.value if hasattr(m.direction, "value") else str(m.direction), "content": m.content}
        for m in msgs
    ]
    return await generate_ai_reply_suggestion(
        contact.name, history, ws.name, api_key=cfg.get("api_key") or None
    )
