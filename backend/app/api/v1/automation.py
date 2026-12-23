# app/api/v1/automation.py
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace, require_workspace_roles
from app.models.models import AutomationLog, AutomationRule, OutboxEvent, utcnow
from app.schemas.schemas import AutomationRuleCreate, AutomationRuleUpdate
from app.services.activity_service import log_activity
from app.services.automation_service import ensure_default_rules
from app.services.outbox_service import dispatch_pending_outbox

router = APIRouter()


def serialize_rule(r: AutomationRule) -> dict:
    return {
        "id": str(r.id),
        "name": r.name,
        "description": r.description or "",
        "trigger": r.trigger,
        "action": r.action,
        "channel": r.channel or "email",
        "template": r.template,
        "config": r.config or {},
        "is_active": bool(r.is_active),
        "run_count": r.run_count or 0,
        "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("")
async def list_rules(ctx=Depends(require_workspace), db: AsyncSession = Depends(get_db)):
    _, ws = ctx
    rules = await ensure_default_rules(db, ws.id)
    return {"rules": [serialize_rule(r) for r in rules], "total": len(rules)}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_rule(
    data: AutomationRuleCreate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    rule = AutomationRule(workspace_id=ws.id, **data.model_dump())
    db.add(rule)
    await db.flush()
    await log_activity(
        db, ws.id, "automation", "created",
        f"Created automation rule '{rule.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(rule.id),
    )
    return serialize_rule(rule)


@router.patch("/{rule_id}")
async def update_rule(
    rule_id: str,
    data: AutomationRuleUpdate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        rid = uuid.UUID(rule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid rule ID")
    rule = await db.scalar(
        select(AutomationRule).where(AutomationRule.id == rid, AutomationRule.workspace_id == ws.id)
    )
    if not rule:
        raise HTTPException(status_code=404, detail="Automation rule not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(rule, k, v)
    rule.updated_at = utcnow()
    await log_activity(
        db, ws.id, "automation", "updated",
        f"Automation rule '{rule.name}' {'enabled' if rule.is_active else 'disabled'}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(rule.id),
    )
    await db.flush()
    return serialize_rule(rule)


@router.delete("/{rule_id}")
async def delete_rule(
    rule_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        rid = uuid.UUID(rule_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid rule ID")
    rule = await db.scalar(
        select(AutomationRule).where(AutomationRule.id == rid, AutomationRule.workspace_id == ws.id)
    )
    if not rule:
        raise HTTPException(status_code=404, detail="Automation rule not found")
    await db.delete(rule)
    await db.flush()
    return {"deleted": True, "id": rule_id}


@router.get("/logs")
async def get_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    total = await db.scalar(
        select(func.count(AutomationLog.id)).where(AutomationLog.workspace_id == ws.id)
    ) or 0
    rows = (
        await db.execute(
            select(AutomationLog, AutomationRule.name)
            .join(AutomationRule, AutomationLog.rule_id == AutomationRule.id)
            .where(AutomationLog.workspace_id == ws.id)
            .order_by(desc(AutomationLog.triggered_at))
            .offset(offset)
            .limit(ps)
        )
    ).all()
    return {
        "logs": [
            {
                "id": str(lg.id),
                "rule_id": str(lg.rule_id),
                "rule_name": rname,
                "trigger": lg.trigger,
                "action": lg.action,
                "status": lg.status,
                "detail": lg.detail,
                "contact_name": (lg.metadata_ or {}).get("contact_name") or (lg.metadata_ or {}).get("name") or "",
                "triggered_at": lg.triggered_at.isoformat(),
            }
            for lg, rname in rows
        ],
        "pagination": pagination_meta(int(total), p, ps),
    }


@router.get("/outbox")
async def list_outbox(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    total = await db.scalar(
        select(func.count(OutboxEvent.id)).where(OutboxEvent.workspace_id == ws.id)
    ) or 0
    rows = (
        await db.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.workspace_id == ws.id)
            .order_by(desc(OutboxEvent.created_at))
            .offset(offset)
            .limit(ps)
        )
    ).all()
    return {
        "events": [
            {
                "id": str(e.id),
                "event_type": e.event_type,
                "status": e.status,
                "attempts": e.attempts,
                "max_attempts": e.max_attempts,
                "last_error": e.last_error,
                "next_retry_at": e.next_retry_at.isoformat() if e.next_retry_at else None,
                "processed_at": e.processed_at.isoformat() if e.processed_at else None,
                "created_at": e.created_at.isoformat(),
            }
            for e in rows
        ],
        "pagination": pagination_meta(int(total), p, ps),
    }


@router.post("/outbox/process")
async def trigger_outbox_dispatch(
    ctx=Depends(require_workspace_roles("owner", "admin")),
):
    """Manually trigger pending outbox dispatch (useful when Celery worker is not running)."""
    return await dispatch_pending_outbox(limit=25)
