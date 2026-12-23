# app/api/v1/workspace.py
from datetime import timedelta
import hashlib
import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import serialize_workspace
from app.core.config import settings
from app.core.database import get_db
from app.core.encryption import (
    EncryptionConfigurationError,
    encrypt_config,
    is_encrypted_value,
    is_sensitive_key,
    mask_config,
)
from app.core.security import require_workspace, require_workspace_roles
from app.models.models import (
    Availability,
    Integration,
    Service,
    Staff,
    StaffInvitation,
    User,
    Workspace,
    utcnow,
)
from app.services.outbox_service import enqueue_outbox_event
from app.schemas.schemas import (
    IntegrationUpdate,
    ServiceCreate,
    ServiceUpdate,
    StaffCreate,
    StaffUpdate,
    WorkspaceUpdate,
)
from app.services.activity_service import log_activity

router = APIRouter()

def _serialize_service(s: Service) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "description": s.description or "",
        "duration_min": s.duration_min,
        "price": float(s.price or 0),
        "location": s.location or "Office",
        "is_active": s.is_active,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def _serialize_staff(st: Staff) -> dict:
    return {
        "id": str(st.id),
        "name": st.name,
        "email": st.email,
        "phone": st.phone or "",
        "title": st.title or "Staff Member",
        "permissions": list(st.permissions or []),
        "invite_status": st.invite_status,
        "is_active": st.is_active,
        "created_at": st.created_at.isoformat() if st.created_at else None,
    }


def _serialize_integration(i: Integration) -> dict:
    return {
        "id": str(i.id),
        "type": i.type,
        "provider": i.provider,
        "config": mask_config(i.config or {}),
        "is_configured": i.is_configured,
        "is_active": i.is_active,
        "last_checked_at": i.last_checked_at.isoformat() if i.last_checked_at else None,
    }


@router.get("")
async def get_workspace(ctx=Depends(require_workspace), db: AsyncSession = Depends(get_db)):
    _, ws = ctx
    services = (await db.scalars(select(Service).where(Service.workspace_id == ws.id))).all()
    staff = (await db.scalars(select(Staff).where(Staff.workspace_id == ws.id))).all()
    return {
        **serialize_workspace(ws),
        "services_count": len(services),
        "staff_count": len(staff),
        "env_integrations": {
            "email": settings.email_configured,
            "sms": settings.sms_configured,
            "ai": settings.ai_configured,
        },
    }


@router.patch("")
async def update_workspace(
    data: WorkspaceUpdate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    payload = data.model_dump(exclude_unset=True)
    for field, val in payload.items():
        if field == "completed_steps" and val is not None:
            ws.completed_steps = sorted(set(int(x) for x in val if 1 <= int(x) <= 8))
        elif field == "operating_hours" and val is not None:
            merged_hours = dict(ws.operating_hours or {})
            for day_key, entry in val.items():
                merged_hours[day_key] = entry
            ws.operating_hours = merged_hours
        elif field == "booking_preferences" and val is not None:
            merged_prefs = dict(ws.booking_preferences or {})
            merged_prefs.update(val)
            ws.booking_preferences = merged_prefs
        else:
            setattr(ws, field, val)
    ws.updated_at = utcnow()
    await log_activity(
        db,
        ws.id,
        "workspace",
        "updated",
        f"Workspace settings updated by {user.full_name}.",
        actor_id=user.id,
        actor_name=user.full_name,
        entity_id=str(ws.id),
    )
    await db.flush()
    return serialize_workspace(ws)


@router.post("/activate")
async def activate_workspace(
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    ws.is_active = True
    ws.onboarding_step = 8
    ws.completed_steps = list(range(1, 9))
    ws.updated_at = utcnow()
    await log_activity(
        db,
        ws.id,
        "workspace",
        "activated",
        f"Workspace '{ws.name}' activated and live.",
        actor_id=user.id,
        actor_name=user.full_name,
        entity_id=str(ws.id),
    )
    await db.flush()
    return {
        "activated": True,
        "message": "Workspace is now live!",
        "workspace": serialize_workspace(ws),
    }


@router.get("/onboarding-status")
async def onboarding_status(ctx=Depends(require_workspace)):
    _, ws = ctx
    completed = sorted(set(ws.completed_steps or []))
    return {
        "current_step": ws.onboarding_step,
        "completed_steps": completed,
        "is_complete": ws.is_active or len(completed) >= 8,
        "slug": ws.slug,
        "public_booking_path": f"/book/{ws.slug}",
    }


# ── Services ───────────────────────────────────────────────────
@router.get("/services")
async def list_services(
    include_inactive: bool = Query(default=False),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    stmt = select(Service).where(Service.workspace_id == ws.id)
    if not include_inactive:
        stmt = stmt.where(Service.is_active == True)
    rows = (await db.scalars(stmt.order_by(Service.created_at.asc()))).all()
    return {"services": [_serialize_service(s) for s in rows], "total": len(rows)}


@router.post("/services", status_code=status.HTTP_201_CREATED)
async def create_service(
    data: ServiceCreate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    svc = Service(workspace_id=ws.id, **data.model_dump())
    db.add(svc)
    await db.flush()
    # Add default Mon-Fri availability windows matching workspace hours
    for day in range(5):
        db.add(Availability(service_id=svc.id, day_of_week=day, start_time="09:00", end_time="17:00"))
    await log_activity(
        db, ws.id, "service", "created", f"Created service '{svc.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(svc.id),
    )
    await db.flush()
    return _serialize_service(svc)


@router.patch("/services/{service_id}")
async def update_service(
    service_id: str,
    data: ServiceUpdate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        sid = uuid.UUID(service_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid service ID")
    svc = await db.scalar(select(Service).where(Service.id == sid, Service.workspace_id == ws.id))
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(svc, k, v)
    svc.updated_at = utcnow()
    await db.flush()
    return _serialize_service(svc)


@router.delete("/services/{service_id}")
async def delete_service(
    service_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        sid = uuid.UUID(service_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid service ID")
    svc = await db.scalar(select(Service).where(Service.id == sid, Service.workspace_id == ws.id))
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    # Soft delete so historical bookings & revenue remain intact
    svc.is_active = False
    svc.updated_at = utcnow()
    await log_activity(
        db, ws.id, "service", "archived", f"Archived service '{svc.name}'.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(svc.id),
    )
    await db.flush()
    return {"deleted": True, "soft_deleted": True, "id": service_id}


# ── Staff ──────────────────────────────────────────────────────
@router.get("/staff")
async def list_staff(ctx=Depends(require_workspace), db: AsyncSession = Depends(get_db)):
    _, ws = ctx
    rows = (
        await db.scalars(
            select(Staff).where(Staff.workspace_id == ws.id).order_by(Staff.created_at.asc())
        )
    ).all()
    return {"staff": [_serialize_staff(s) for s in rows], "total": len(rows)}


@router.post("/staff", status_code=status.HTTP_201_CREATED)
async def create_staff(
    data: StaffCreate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    existing = await db.scalar(
        select(Staff).where(Staff.workspace_id == ws.id, Staff.email == data.email.strip().lower())
    )
    if existing:
        raise HTTPException(status_code=400, detail="A staff member with this email already exists")
    st = Staff(
        workspace_id=ws.id,
        name=data.name.strip(),
        email=data.email.strip().lower(),
        phone=data.phone or "",
        title=data.title or "Staff Member",
        permissions=data.permissions,
        invite_status="invited",
    )
    db.add(st)
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(status_code=409, detail="A staff member with this email already exists")
    await log_activity(
        db, ws.id, "staff", "added", f"Added staff member '{st.name}' ({st.email}).",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(st.id),
    )
    return _serialize_staff(st)


@router.patch("/staff/{staff_id}")
async def update_staff(
    staff_id: str,
    data: StaffUpdate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid staff ID")
    st = await db.scalar(select(Staff).where(Staff.id == sid, Staff.workspace_id == ws.id))
    if not st:
        raise HTTPException(status_code=404, detail="Staff member not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(st, k, v)
    st.updated_at = utcnow()
    await db.flush()
    return _serialize_staff(st)


@router.delete("/staff/{staff_id}")
async def delete_staff(
    staff_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid staff ID")
    st = await db.scalar(select(Staff).where(Staff.id == sid, Staff.workspace_id == ws.id))
    if not st:
        raise HTTPException(status_code=404, detail="Staff member not found")
    await db.delete(st)
    await db.flush()
    return {"deleted": True, "id": staff_id}


# ── Staff Invitations (P3) ─────────────────────────────────────
@router.post("/staff/{staff_id}/invite", status_code=status.HTTP_201_CREATED)
async def create_staff_invitation(
    staff_id: str,
    role: str = Query(default="staff", pattern="^(staff|admin)$"),
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        sid = uuid.UUID(staff_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid staff ID")
    st = await db.scalar(select(Staff).where(Staff.id == sid, Staff.workspace_id == ws.id))
    if not st:
        raise HTTPException(status_code=404, detail="Staff member not found")
    if st.user_id is not None:
        raise HTTPException(status_code=400, detail="This staff member already has an active login account")

    existing_user = await db.scalar(select(User).where(User.email == st.email.strip().lower()))
    if existing_user:
        raise HTTPException(status_code=409, detail="A user account with this email already exists")

    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = utcnow() + timedelta(hours=72)

    invite = StaffInvitation(
        workspace_id=ws.id,
        staff_id=st.id,
        email=st.email.strip().lower(),
        name=st.name,
        title=st.title or "Staff Member",
        role=role,
        permissions=list(st.permissions or ["inbox", "bookings"]),
        token_hash=token_hash,
        expires_at=expires_at,
        created_by_id=user.id,
    )
    db.add(invite)
    st.invite_status = "invited"
    await db.flush()

    invite_path = f"/invite/{raw_token}"
    invite_url = f"{settings.PUBLIC_APP_URL.rstrip('/')}{invite_path}"

    email_ready = settings.email_configured or bool(
        await db.scalar(
            select(Integration.id).where(
                Integration.workspace_id == ws.id,
                Integration.type == "email",
                Integration.is_active == True,
                Integration.is_configured == True,
            )
        )
    )
    if email_ready:
        await enqueue_outbox_event(
            db,
            ws.id,
            "send_invite_email",
            f"staff_invite:{invite.id}",
            {
                "to": invite.email,
                "subject": f"You're invited to join {ws.name} on CareOps",
                "body": (
                    f"Hi {invite.name},\n\nYou have been invited to join {ws.name} as {role}.\n"
                    f"Accept your invitation (valid 72 hours):\n{invite_url}\n\n{ws.name}"
                ),
                "from_name": ws.name,
            },
        )

    await log_activity(
        db, ws.id, "staff", "invited",
        f"Created invitation for {invite.email} ({role}).",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(invite.id),
    )

    resp = {
        "invitation_id": str(invite.id),
        "email": invite.email,
        "role": invite.role,
        "expires_at": invite.expires_at.isoformat(),
        "email_queued": email_ready,
    }
    # Never expose raw invitation tokens in production logs or public endpoints.
    # For local development/testing when email is unconfigured, return path explicitly to the owner/admin caller.
    if settings.ENVIRONMENT.lower() != "production":
        resp["dev_invite_path"] = invite_path
    return resp


@router.get("/invitations")
async def list_invitations(
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    rows = (
        await db.scalars(
            select(StaffInvitation)
            .where(StaffInvitation.workspace_id == ws.id)
            .order_by(StaffInvitation.created_at.desc())
        )
    ).all()
    now = utcnow()
    return {
        "invitations": [
            {
                "id": str(inv.id),
                "staff_id": str(inv.staff_id) if inv.staff_id else None,
                "name": inv.name,
                "email": inv.email,
                "role": inv.role,
                "status": "accepted" if inv.accepted_at else ("expired" if inv.expires_at < now else "pending"),
                "expires_at": inv.expires_at.isoformat(),
                "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
            }
            for inv in rows
        ]
    }


# ── Integrations ───────────────────────────────────────────────
@router.get("/integrations")
async def list_integrations(
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    rows = (
        await db.scalars(select(Integration).where(Integration.workspace_id == ws.id))
    ).all()
    by_type = {r.type: _serialize_integration(r) for r in rows}

    # Present full catalog honestly indicating env vs workspace configuration and real support status
    catalog = [
        ("email", "sendgrid", "SendGrid", "Email delivery", settings.email_configured, True),
        ("sms", "twilio", "Twilio", "SMS messaging", settings.sms_configured, True),
        ("ai", "gemini", "Google Gemini", "AI reply suggestions", settings.ai_configured, True),
        ("calendar", "google", "Google Calendar", "Calendar sync (not yet implemented)", False, False),
        ("storage", "s3", "AWS S3", "Form file storage (not yet implemented)", False, False),
    ]
    items = []
    for int_type, provider, label, desc, env_ready, supported in catalog:
        saved = by_type.get(int_type) if supported else None
        items.append({
            "type": int_type,
            "provider": saved["provider"] if saved else provider,
            "label": label,
            "description": desc,
            "supported": supported,
            "is_configured": bool(supported and ((saved and saved["is_configured"]) or env_ready)),
            "is_active": bool(supported and ((saved and saved["is_active"]) or env_ready)),
            "source": (
                "unsupported"
                if not supported
                else ("workspace" if (saved and saved["is_configured"]) else ("environment" if env_ready else "none"))
            ),
            "config": saved["config"] if saved else {},
        })
    return {"integrations": items}


@router.put("/integrations")
async def upsert_integration(
    data: IntegrationUpdate,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    integ = await db.scalar(
        select(Integration).where(Integration.workspace_id == ws.id, Integration.type == data.type)
    )
    existing_cfg = dict(integ.config or {}) if integ else {}
    merged_cfg = dict(existing_cfg)
    for k, v in (data.config or {}).items():
        # Preserve existing secret if caller submits masked placeholder
        if isinstance(v, str) and v.startswith("••••"):
            continue
        merged_cfg[k] = v

    # Encrypt sensitive fields at rest; fail safely (503) if key is missing/invalid
    has_new_plaintext_secret = any(
        is_sensitive_key(k) and isinstance(v, str) and v and not is_encrypted_value(v)
        for k, v in merged_cfg.items()
    )
    if has_new_plaintext_secret:
        try:
            merged_cfg = encrypt_config(merged_cfg)
        except EncryptionConfigurationError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            )

    has_creds = any(bool(v) for v in merged_cfg.values())
    if not integ:
        integ = Integration(
            workspace_id=ws.id,
            type=data.type,
            provider=data.provider,
            config=merged_cfg,
            is_configured=has_creds,
            is_active=data.is_active and has_creds,
            last_checked_at=utcnow(),
        )
        db.add(integ)
    else:
        integ.provider = data.provider
        integ.config = merged_cfg
        integ.is_configured = has_creds
        integ.is_active = data.is_active and has_creds
        integ.last_checked_at = utcnow()
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Integration already exists for this workspace")
    await log_activity(
        db, ws.id, "integration", "updated",
        f"Updated {data.type} integration ({data.provider}).",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(integ.id),
    )
    return _serialize_integration(integ)


@router.delete("/integrations/{int_type}")
async def disconnect_integration(
    int_type: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    integ = await db.scalar(
        select(Integration).where(Integration.workspace_id == ws.id, Integration.type == int_type)
    )
    if integ:
        await db.delete(integ)
        await db.flush()
    return {"disconnected": True, "type": int_type}
