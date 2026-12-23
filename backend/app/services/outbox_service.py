# app/services/outbox_service.py
"""
Transactional Outbox Service.
Persists outbound provider work in `outbox_events` inside the caller's DB transaction
so external HTTP requests (SendGrid, Twilio) NEVER hold database transactions open.

Workers claim pending/retryable events in a short transaction, commit, execute HTTP
outside any transaction, and record completion/backoff retry in a second short transaction.
"""
from datetime import timedelta
import logging
from typing import Optional
import uuid

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.encryption import DecryptionError, EncryptionConfigurationError, decrypt_config
from app.core.timezone_utils import utc_now_naive
from app.integrations.providers import send_email, send_sms
from app.models.models import AutomationLog, Integration, Message, OutboxEvent

logger = logging.getLogger(__name__)


async def enqueue_outbox_event(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    event_type: str,
    idempotency_key: str,
    payload: dict,
    *,
    max_attempts: int = 3,
) -> Optional[OutboxEvent]:
    """Insert an OutboxEvent idempotently inside the caller's active transaction."""
    existing = await db.scalar(
        select(OutboxEvent.id).where(OutboxEvent.idempotency_key == idempotency_key)
    )
    if existing is not None:
        return None
    evt = OutboxEvent(
        workspace_id=workspace_id,
        event_type=event_type,
        idempotency_key=idempotency_key,
        payload=payload,
        status="pending",
        attempts=0,
        max_attempts=max_attempts,
        next_retry_at=utc_now_naive(),
    )
    try:
        async with db.begin_nested():
            db.add(evt)
            await db.flush()
        return evt
    except IntegrityError:
        # Duplicate idempotency key raced concurrently — safely ignore
        return None


def _compute_backoff_seconds(attempts: int) -> int:
    return min(3600, (2 ** max(1, attempts)) * 30)


async def _load_decrypted_integration(
    db: AsyncSession, workspace_id: uuid.UUID, int_type: str
) -> tuple[dict, Optional[str]]:
    integ = await db.scalar(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.type == int_type,
            Integration.is_active == True,
        )
    )
    if not integ or not isinstance(integ.config, dict):
        return {}, None
    try:
        return decrypt_config(integ.config), None
    except (DecryptionError, EncryptionConfigurationError) as exc:
        return {}, str(exc)


async def process_outbox_event(
    event_id: uuid.UUID,
    *,
    session_factory=AsyncSessionLocal,
) -> dict:
    """
    Process a single OutboxEvent using short DB transactions:
      Tx 1: Claim event (status='processing', attempts+=1) + read encrypted credentials
      (No DB tx open): Execute external SendGrid / Twilio call
      Tx 2: Persist final status, backoff retry if failed, and update linked Message/AutomationLog
    """
    now = utc_now_naive()
    async with session_factory() as db:
        # Atomic conditional claim prevents two concurrent workers from dispatching the same event.
        claim_res = await db.execute(
            update(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.status == "pending",
                OutboxEvent.attempts < OutboxEvent.max_attempts,
            )
            .values(
                status="processing",
                attempts=OutboxEvent.attempts + 1,
                updated_at=now,
            )
        )
        if not claim_res.rowcount:
            existing = await db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
            if existing and existing.status == "pending" and existing.attempts >= existing.max_attempts:
                existing.status = "failed"
                existing.last_error = existing.last_error or "Maximum retry attempts reached."
                await db.commit()
                return {"id": str(event_id), "status": "failed"}
            await db.rollback()
            return {"id": str(event_id), "skipped": True}

        evt = await db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
        if not evt:
            await db.rollback()
            return {"id": str(event_id), "skipped": True}
        ev_type = evt.event_type
        ws_id = evt.workspace_id
        payload = dict(evt.payload or {})
        attempts = evt.attempts
        max_attempts = evt.max_attempts
        msg_id = payload.get("message_id")
        log_id = payload.get("automation_log_id")

        int_type = "sms" if ev_type == "send_sms" else "email"
        cfg, cred_err = await _load_decrypted_integration(db, ws_id, int_type)
        await db.commit()

    # External call strictly OUTSIDE any database transaction
    if cred_err:
        result = {"sent": False, "status": "failed", "detail": cred_err}
    elif ev_type in ("send_email", "send_invite_email"):
        to_email = payload.get("to") or ""
        if not to_email:
            result = {"sent": False, "status": "failed", "detail": "Missing recipient email"}
        else:
            result = await send_email(
                to_email,
                payload.get("subject") or "Update from CareOps",
                payload.get("body") or "",
                api_key=cfg.get("api_key") or None,
                from_email=cfg.get("from_email") or None,
                from_name=payload.get("from_name") or None,
            )
    elif ev_type == "send_sms":
        to_phone = payload.get("to") or ""
        if not to_phone:
            result = {"sent": False, "status": "failed", "detail": "Missing recipient phone"}
        else:
            result = await send_sms(
                to_phone,
                payload.get("body") or "",
                account_sid=cfg.get("account_sid") or None,
                auth_token=cfg.get("auth_token") or None,
                from_phone=cfg.get("from_phone") or None,
            )
    else:
        result = {"sent": False, "status": "failed", "detail": f"Unknown outbox event_type: {ev_type}"}

    # Tx 2: Record outcome safely (never log message body or credentials)
    done_at = utc_now_naive()
    async with session_factory() as db:
        evt = await db.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
        if not evt:
            return {"id": str(event_id), "status": "missing"}
        if result["sent"]:
            evt.status = "completed"
            evt.processed_at = done_at
            evt.last_error = None
            new_delivery = "sent"
        elif result["status"] == "unconfigured":
            evt.status = "unconfigured"
            evt.processed_at = done_at
            evt.last_error = result["detail"]
            new_delivery = "unconfigured"
        else:
            evt.last_error = result["detail"]
            if attempts < max_attempts:
                evt.status = "pending"
                evt.next_retry_at = done_at + timedelta(seconds=_compute_backoff_seconds(attempts))
            else:
                evt.status = "failed"
                evt.processed_at = done_at
            new_delivery = "failed"
        evt.updated_at = done_at

        if msg_id:
            try:
                m = await db.scalar(select(Message).where(Message.id == uuid.UUID(str(msg_id))))
                if m:
                    m.delivery_status = new_delivery
            except ValueError:
                pass
        if log_id:
            try:
                lg = await db.scalar(select(AutomationLog).where(AutomationLog.id == uuid.UUID(str(log_id))))
                if lg:
                    lg.status = "success" if new_delivery == "sent" else new_delivery
                    lg.detail = result["detail"]
            except ValueError:
                pass
        await db.commit()

    logger.info(
        f"Outbox event {event_id} ({ev_type}) -> {evt.status} (attempt {attempts}/{max_attempts})"
    )
    return {"id": str(event_id), "status": evt.status, "detail": result["detail"]}


async def dispatch_pending_outbox(
    limit: int = 25,
    *,
    session_factory=AsyncSessionLocal,
) -> dict:
    """Claim and process due pending outbox events."""
    now = utc_now_naive()
    async with session_factory() as db:
        ids = list(
            (
                await db.scalars(
                    select(OutboxEvent.id)
                    .where(
                        OutboxEvent.status == "pending",
                        OutboxEvent.attempts < OutboxEvent.max_attempts,
                        or_(OutboxEvent.next_retry_at.is_(None), OutboxEvent.next_retry_at <= now),
                    )
                    .order_by(OutboxEvent.created_at.asc())
                    .limit(limit)
                )
            ).all()
        )
    outcomes = []
    for eid in ids:
        outcomes.append(await process_outbox_event(eid, session_factory=session_factory))
    return {"processed": len(outcomes), "results": outcomes}
