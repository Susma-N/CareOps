# app/api/v1/auth.py
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.models.models import (
    DEFAULT_BOOKING_PREFS,
    DEFAULT_OPERATING_HOURS,
    Staff,
    User,
    UserRole,
    Workspace,
)
from app.schemas.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    TokenResponse,
    UserOut,
)
from app.services.activity_service import log_activity
from app.services.automation_service import ensure_default_rules

router = APIRouter()


def _slugify(value: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (value or "workspace").lower()).strip("-")
    return (base[:60] or "workspace") + "-" + uuid.uuid4().hex[:6]


def serialize_user(user: User) -> UserOut:
    return UserOut(
        id=str(user.id),
        email=user.email,
        full_name=user.full_name,
        role=user.role.value if hasattr(user.role, "value") else str(user.role),
        workspace_id=str(user.workspace_id) if user.workspace_id else None,
        permissions=list(user.permissions or []),
    )


def serialize_workspace(ws: Workspace) -> dict:
    return {
        "id": str(ws.id),
        "owner_id": str(ws.owner_id),
        "name": ws.name,
        "slug": ws.slug,
        "business_type": ws.business_type,
        "address": ws.address or "",
        "timezone": ws.timezone,
        "contact_email": ws.contact_email or "",
        "phone": ws.phone or "",
        "operating_hours": ws.operating_hours or DEFAULT_OPERATING_HOURS,
        "booking_preferences": ws.booking_preferences or DEFAULT_BOOKING_PREFS,
        "contact_form_fields": ws.contact_form_fields or ["name", "email", "phone", "message"],
        "onboarding_step": ws.onboarding_step,
        "completed_steps": list(ws.completed_steps or []),
        "is_active": ws.is_active,
        "settings": ws.settings or {},
        "created_at": ws.created_at.isoformat() if ws.created_at else None,
    }


@router.post("/signup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def signup(data: SignupRequest, db: AsyncSession = Depends(get_db)):
    email_norm = data.email.strip().lower()
    existing = await db.scalar(select(User).where(User.email == email_norm))
    if existing:
        raise HTTPException(status_code=400, detail="An account with this email already exists")

    user = User(
        email=email_norm,
        hashed_pw=hash_password(data.password),
        full_name=data.full_name.strip(),
        role=UserRole.owner,
    )
    db.add(user)
    await db.flush()

    ws_name = (data.business_name or f"{user.full_name}'s Business").strip()
    workspace = Workspace(
        owner_id=user.id,
        name=ws_name,
        slug=_slugify(ws_name),
        contact_email=email_norm,
        operating_hours=dict(DEFAULT_OPERATING_HOURS),
        booking_preferences=dict(DEFAULT_BOOKING_PREFS),
        contact_form_fields=["name", "email", "phone", "message"],
        onboarding_step=1,
        completed_steps=[],
        is_active=False,
    )
    db.add(workspace)
    await db.flush()

    user.workspace_id = workspace.id

    # Seed owner as first staff record for assignment convenience
    db.add(
        Staff(
            workspace_id=workspace.id,
            user_id=user.id,
            name=user.full_name,
            email=email_norm,
            title="Owner",
            permissions=["dashboard", "inbox", "bookings", "contacts", "forms", "inventory", "automation", "settings"],
            invite_status="active",
        )
    )
    await ensure_default_rules(db, workspace.id)
    await log_activity(
        db,
        workspace.id,
        "workspace",
        "created",
        f"Workspace '{ws_name}' created by {user.full_name}.",
        actor_id=user.id,
        actor_name=user.full_name,
        entity_id=str(workspace.id),
    )

    token = create_access_token({
        "sub": str(user.id),
        "role": user.role.value,
        "ws": str(workspace.id),
        "tv": int(user.token_version or 0),
    })
    return TokenResponse(
        access_token=token,
        user=serialize_user(user),
        workspace=serialize_workspace(workspace),
    )


@router.post("/login", response_model=TokenResponse)
async def login(data: LoginRequest, db: AsyncSession = Depends(get_db)):
    email_norm = data.email.strip().lower()
    user = await db.scalar(select(User).where(User.email == email_norm))
    if not user or not verify_password(data.password, user.hashed_pw):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    workspace = None
    if user.workspace_id:
        workspace = await db.scalar(select(Workspace).where(Workspace.id == user.workspace_id))

    token = create_access_token({
        "sub": str(user.id),
        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
        "ws": str(user.workspace_id) if user.workspace_id else "",
        "tv": int(user.token_version or 0),
    })
    return TokenResponse(
        access_token=token,
        user=serialize_user(user),
        workspace=serialize_workspace(workspace) if workspace else None,
    )


@router.get("/me")
async def me(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    workspace = None
    if user.workspace_id:
        workspace = await db.scalar(select(Workspace).where(Workspace.id == user.workspace_id))
    return {
        "user": serialize_user(user),
        "workspace": serialize_workspace(workspace) if workspace else None,
    }


@router.patch("/me")
async def update_profile(
    data: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    user.full_name = data.full_name.strip()
    await db.flush()
    return {"user": serialize_user(user)}


@router.post("/change-password")
async def change_password(
    data: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(data.current_password, user.hashed_pw):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.hashed_pw = hash_password(data.new_password)
    user.token_version = int(user.token_version or 0) + 1
    await db.flush()
    new_token = create_access_token({
        "sub": str(user.id),
        "role": user.role.value if hasattr(user.role, "value") else str(user.role),
        "ws": str(user.workspace_id) if user.workspace_id else "",
        "tv": int(user.token_version),
    })
    return {
        "updated": True,
        "message": "Password updated successfully. Previous sessions have been invalidated.",
        "access_token": new_token,
        "token_type": "bearer",
    }
