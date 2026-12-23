# app/schemas/schemas.py
from datetime import datetime
from typing import Dict, List, Optional
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator


# ── Auth ───────────────────────────────────────────────────────
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=72)
    full_name: str = Field(..., min_length=1, max_length=255)
    business_name: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    workspace_id: Optional[str] = None
    permissions: List[str] = []


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    workspace: Optional[dict] = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=6, max_length=72)


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=255)


# ── Workspace & Onboarding ─────────────────────────────────────
class OperatingHourEntry(BaseModel):
    enabled: bool = True
    open: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    close: str = Field(default="17:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def validate_range(self):
        if self.enabled:
            oh, om = (int(x) for x in self.open.split(":"))
            ch, cm = (int(x) for x in self.close.split(":"))
            if (oh * 60 + om) >= (ch * 60 + cm):
                raise ValueError("Opening time must be earlier than closing time")
        return self


class BookingPreferencesSchema(BaseModel):
    slot_interval_min: int = Field(default=30, ge=5, le=240)
    buffer_min: int = Field(default=0, ge=0, le=120)
    auto_confirm: bool = False
    allow_public_booking: bool = True
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


class WorkspaceUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    business_type: Optional[str] = Field(default=None, max_length=100)
    address: Optional[str] = None
    timezone: Optional[str] = Field(default=None, max_length=100)
    contact_email: Optional[str] = Field(default=None, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=50)
    operating_hours: Optional[Dict[str, OperatingHourEntry]] = None
    booking_preferences: Optional[BookingPreferencesSchema] = None
    contact_form_fields: Optional[List[str]] = None
    onboarding_step: Optional[int] = Field(default=None, ge=1, le=8)
    completed_steps: Optional[List[int]] = None
    settings: Optional[dict] = None

    @field_validator("operating_hours")
    @classmethod
    def validate_day_keys(cls, v):
        if v is not None:
            valid_keys = {str(i) for i in range(7)}
            invalid = set(v.keys()) - valid_keys
            if invalid:
                raise ValueError(f"Operating hour keys must be '0'..'6' (Mon..Sun); got {sorted(invalid)}")
        return v

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, v):
        if v is not None and v.strip():
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
            try:
                ZoneInfo(v.strip())
            except ZoneInfoNotFoundError:
                raise ValueError(f"Unknown timezone: {v}")
            return v.strip()
        return v


class ServiceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = ""
    duration_min: int = Field(default=60, ge=15, le=480)
    price: float = Field(default=0.0, ge=0)
    location: Optional[str] = "Office"
    is_active: bool = True


class ServiceUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    duration_min: Optional[int] = Field(default=None, ge=15, le=480)
    price: Optional[float] = Field(default=None, ge=0)
    location: Optional[str] = None
    is_active: Optional[bool] = None


class StaffCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    phone: Optional[str] = ""
    title: Optional[str] = "Staff Member"
    permissions: List[str] = ["inbox", "bookings"]


class StaffUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    title: Optional[str] = None
    permissions: Optional[List[str]] = None
    is_active: Optional[bool] = None


class IntegrationUpdate(BaseModel):
    type: str = Field(..., pattern="^(email|sms|calendar|storage|ai)$")
    provider: str = Field(..., min_length=1, max_length=100)
    config: dict = Field(default_factory=dict)
    is_active: bool = True


# ── Contacts ───────────────────────────────────────────────────
class ContactCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: Optional[str] = ""
    phone: Optional[str] = ""
    source: str = "manual"
    tags: List[str] = Field(default_factory=list)
    notes: Optional[str] = ""


class ContactUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    tags: Optional[List[str]] = None
    notes: Optional[str] = None
    automation_paused: Optional[bool] = None


# ── Bookings ───────────────────────────────────────────────────
class BookingCreate(BaseModel):
    service_id: str
    contact_id: str
    staff_id: Optional[str] = None
    scheduled_at: datetime
    notes: Optional[str] = ""
    status: Optional[str] = None


class BookingUpdate(BaseModel):
    service_id: Optional[str] = None
    staff_id: Optional[str] = None
    scheduled_at: Optional[datetime] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class BookingStatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(pending|confirmed|completed|no_show|cancelled)$")


# ── Inbox / Messages ───────────────────────────────────────────
class SendMessageRequest(BaseModel):
    contact_id: str
    content: str = Field(..., min_length=1)
    channel: str = Field(default="email", pattern="^(email|sms|system)$")
    direction: str = Field(default="outbound", pattern="^(inbound|outbound)$")
    subject: Optional[str] = None


class AISuggestRequest(BaseModel):
    contact_id: str


# ── Forms ──────────────────────────────────────────────────────
class FormCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = ""
    form_type: str = "intake"
    fields: List[dict] = Field(default_factory=list)
    is_required: bool = True
    send_on_booking: bool = True


class FormUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    form_type: Optional[str] = None
    fields: Optional[List[dict]] = None
    is_required: Optional[bool] = None
    send_on_booking: Optional[bool] = None
    is_active: Optional[bool] = None


class FormSubmissionCreate(BaseModel):
    form_id: str
    contact_id: str
    booking_id: Optional[str] = None
    due_at: Optional[datetime] = None
    data: dict = Field(default_factory=dict)
    status: str = Field(default="pending", pattern="^(pending|completed|overdue)$")


class FormSubmissionUpdate(BaseModel):
    data: Optional[dict] = None
    status: Optional[str] = Field(default=None, pattern="^(pending|completed|overdue)$")


# ── Inventory ──────────────────────────────────────────────────
class InventoryCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    sku: Optional[str] = None
    category: Optional[str] = "Supplies"
    quantity: int = Field(default=0, ge=0)
    max_quantity: int = Field(default=100, ge=1)
    low_threshold: int = Field(default=5, ge=0)
    unit: str = "units"
    unit_cost: float = Field(default=0.0, ge=0)
    notes: Optional[str] = ""


class InventoryUpdate(BaseModel):
    name: Optional[str] = None
    sku: Optional[str] = None
    category: Optional[str] = None
    low_threshold: Optional[int] = Field(default=None, ge=0)
    max_quantity: Optional[int] = Field(default=None, ge=1)
    unit: Optional[str] = None
    unit_cost: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = None


class InventoryAdjustRequest(BaseModel):
    quantity_delta: int
    change_type: str = Field(default="restock", pattern="^(restock|usage|adjustment)$")
    reason: Optional[str] = ""


# ── Automation ─────────────────────────────────────────────────
class AutomationRuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = ""
    trigger: str = Field(..., min_length=1, max_length=100)
    action: str = Field(..., min_length=1, max_length=100)
    channel: str = "email"
    template: Optional[str] = "welcome"
    is_active: bool = True
    config: dict = Field(default_factory=dict)


class AutomationRuleUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None
    channel: Optional[str] = None
    template: Optional[str] = None
    config: Optional[dict] = None


# ── Public Booking & Contact ───────────────────────────────────
class PublicBookingRequest(BaseModel):
    service_id: str
    staff_id: Optional[str] = None
    date: str  # YYYY-MM-DD
    time: str  # HH:MM
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    phone: Optional[str] = ""
    notes: Optional[str] = ""


class PublicContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    phone: Optional[str] = ""
    message: str = Field(..., min_length=1)
