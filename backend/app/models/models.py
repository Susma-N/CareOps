# app/models/models.py — Relational SQLAlchemy models (PostgreSQL + SQLite portable)
import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CHAR,
    Column,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship

from app.core.database import Base


def utcnow() -> datetime:
    """Return naive UTC datetime for broad compatibility across SQLite and PostgreSQL TIMESTAMP."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class GUID(TypeDecorator):
    """Platform-independent UUID type: native PostgreSQL UUID, CHAR(36) on SQLite."""
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID(as_uuid=True))
        return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
        return str(value) if isinstance(value, uuid.UUID) else str(uuid.UUID(str(value)))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


class UserRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    staff = "staff"


class BookingStatus(str, enum.Enum):
    pending = "pending"
    confirmed = "confirmed"
    completed = "completed"
    no_show = "no_show"
    cancelled = "cancelled"


class MessageChannel(str, enum.Enum):
    email = "email"
    sms = "sms"
    system = "system"


class MessageDirection(str, enum.Enum):
    inbound = "inbound"
    outbound = "outbound"
    automated = "automated"


class FormStatus(str, enum.Enum):
    pending = "pending"
    completed = "completed"
    overdue = "overdue"


DEFAULT_OPERATING_HOURS = {
    str(d): {"enabled": d < 5, "open": "09:00", "close": "17:00"} for d in range(7)
}

DEFAULT_BOOKING_PREFS = {
    "slot_interval_min": 30,
    "buffer_min": 0,
    "auto_confirm": False,
    "allow_public_booking": True,
    "currency": "USD",
}


# ── User ───────────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_pw = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    role = Column(SAEnum(UserRole, native_enum=False), default=UserRole.owner, nullable=False)
    workspace_id = Column(
        GUID(),
        ForeignKey("workspaces.id", ondelete="SET NULL", use_alter=True, name="fk_users_workspace_id"),
        nullable=True,
        index=True,
    )
    permissions = Column(JSON, default=lambda: [
        "dashboard", "inbox", "bookings", "contacts", "forms", "inventory", "automation", "settings"
    ])
    is_active = Column(Boolean, default=True, nullable=False)
    token_version = Column(Integer, default=0, server_default="0", nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ── Workspace ──────────────────────────────────────────────────
class Workspace(Base):
    __tablename__ = "workspaces"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    owner_id = Column(
        GUID(),
        ForeignKey("users.id", ondelete="CASCADE", use_alter=True, name="fk_workspaces_owner_id"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    slug = Column(String(120), unique=True, nullable=False, index=True)
    business_type = Column(String(100), default="Service Business")
    address = Column(Text, default="")
    timezone = Column(String(100), default="America/New_York")
    contact_email = Column(String(255), default="")
    phone = Column(String(50), default="")
    operating_hours = Column(JSON, default=lambda: dict(DEFAULT_OPERATING_HOURS))
    booking_preferences = Column(JSON, default=lambda: dict(DEFAULT_BOOKING_PREFS))
    contact_form_fields = Column(JSON, default=lambda: ["name", "email", "phone", "message"])
    onboarding_step = Column(Integer, default=1, nullable=False)
    completed_steps = Column(JSON, default=list)
    is_active = Column(Boolean, default=False, nullable=False)
    settings = Column(JSON, default=dict)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    contacts = relationship("Contact", back_populates="workspace", cascade="all, delete-orphan")
    services = relationship("Service", back_populates="workspace", cascade="all, delete-orphan")
    bookings = relationship("Booking", back_populates="workspace", cascade="all, delete-orphan")
    integrations = relationship("Integration", back_populates="workspace", cascade="all, delete-orphan")
    staff_members = relationship("Staff", back_populates="workspace", cascade="all, delete-orphan")


# ── Staff ──────────────────────────────────────────────────────
class Staff(Base):
    __tablename__ = "staff"
    __table_args__ = (
        UniqueConstraint("workspace_id", "email", name="uq_staff_workspace_email"),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False)
    phone = Column(String(50), default="")
    title = Column(String(100), default="Staff Member")
    permissions = Column(JSON, default=lambda: ["inbox", "bookings"])
    invite_status = Column(String(30), default="active")  # active | invited
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    workspace = relationship("Workspace", back_populates="staff_members")


# ── Integration ────────────────────────────────────────────────
class Integration(Base):
    __tablename__ = "integrations"
    __table_args__ = (
        UniqueConstraint("workspace_id", "type", name="uq_integrations_workspace_type"),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    type = Column(String(50), nullable=False)      # email | sms | calendar | storage | ai
    provider = Column(String(100), nullable=False)  # sendgrid | twilio | google | s3 | gemini
    config = Column(JSON, default=dict)
    is_configured = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=False, nullable=False)
    last_checked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    workspace = relationship("Workspace", back_populates="integrations")


# ── Contact / Customer ─────────────────────────────────────────
class Contact(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        Index("ix_contacts_workspace_email", "workspace_id", "email"),
        Index(
            "uq_contacts_workspace_email_nonempty",
            "workspace_id",
            "email",
            unique=True,
            sqlite_where=text("email IS NOT NULL AND email != ''"),
            postgresql_where=text("email IS NOT NULL AND email != ''"),
        ),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), default="", index=True)
    phone = Column(String(50), default="")
    source = Column(String(50), default="manual")  # form | booking | manual | public_booking
    tags = Column(JSON, default=list)
    notes = Column(Text, default="")
    metadata_ = Column("metadata", JSON, default=dict)
    automation_paused = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    workspace = relationship("Workspace", back_populates="contacts")
    bookings = relationship("Booking", back_populates="contact", cascade="all, delete-orphan")
    messages = relationship("Message", back_populates="contact", cascade="all, delete-orphan")


# ── Service ────────────────────────────────────────────────────
class Service(Base):
    __tablename__ = "services"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    duration_min = Column(Integer, default=60, nullable=False)
    price = Column(Float, default=0.0, nullable=False)
    location = Column(String(255), default="Office")
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    workspace = relationship("Workspace", back_populates="services")
    bookings = relationship("Booking", back_populates="service")
    availabilities = relationship("Availability", back_populates="service", cascade="all, delete-orphan")


# ── Availability ───────────────────────────────────────────────
class Availability(Base):
    __tablename__ = "availability"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    service_id = Column(GUID(), ForeignKey("services.id", ondelete="CASCADE"), nullable=False, index=True)
    day_of_week = Column(Integer, nullable=False)  # 0=Mon … 6=Sun
    start_time = Column(String(10), nullable=False)  # "09:00"
    end_time = Column(String(10), nullable=False)    # "17:00"

    service = relationship("Service", back_populates="availabilities")


# ── Booking ────────────────────────────────────────────────────
class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        Index("ix_bookings_workspace_scheduled", "workspace_id", "scheduled_at"),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    service_id = Column(GUID(), ForeignKey("services.id", ondelete="RESTRICT"), nullable=False, index=True)
    contact_id = Column(GUID(), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(GUID(), ForeignKey("staff.id", ondelete="SET NULL"), nullable=True, index=True)
    scheduled_at = Column(DateTime, nullable=False, index=True)
    end_at = Column(DateTime, nullable=False)
    duration_min = Column(Integer, default=60, nullable=False)
    price = Column(Float, default=0.0, nullable=False)
    # Booking fields
    status = Column(SAEnum(BookingStatus, native_enum=False), default=BookingStatus.pending, nullable=False, index=True)
    notes = Column(Text, default="")
    source = Column(String(30), default="internal")
    reminder_sent_at = Column(DateTime, nullable=True, index=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    workspace = relationship("Workspace", back_populates="bookings")
    service = relationship("Service", back_populates="bookings")
    contact = relationship("Contact", back_populates="bookings")
    staff = relationship("Staff")


# ── Message ────────────────────────────────────────────────────
class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_workspace_contact_sent", "workspace_id", "contact_id", "sent_at"),
        Index("ix_messages_workspace_unread", "workspace_id", "direction", "is_read"),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    contact_id = Column(GUID(), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_user_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    direction = Column(SAEnum(MessageDirection, native_enum=False), nullable=False)
    channel = Column(SAEnum(MessageChannel, native_enum=False), nullable=False)
    subject = Column(String(255), nullable=True)
    content = Column(Text, nullable=False)
    delivery_status = Column(String(30), default="stored")  # stored | sent | failed | unconfigured
    is_automated = Column(Boolean, default=False, nullable=False)
    is_read = Column(Boolean, default=False, nullable=False)
    sent_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    metadata_ = Column("metadata", JSON, default=dict)

    contact = relationship("Contact", back_populates="messages")


# ── Form & Submissions ─────────────────────────────────────────
class Form(Base):
    __tablename__ = "forms"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    file_url = Column(Text, nullable=True)
    form_type = Column(String(50), default="intake")  # intake | agreement | waiver | survey | contact
    fields = Column(JSON, default=list)
    is_required = Column(Boolean, default=True, nullable=False)
    send_on_booking = Column(Boolean, default=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    submissions = relationship("FormSubmission", back_populates="form")


class FormSubmission(Base):
    __tablename__ = "form_submissions"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    form_id = Column(GUID(), ForeignKey("forms.id", ondelete="RESTRICT"), nullable=False, index=True)
    booking_id = Column(GUID(), ForeignKey("bookings.id", ondelete="SET NULL"), nullable=True)
    contact_id = Column(GUID(), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(SAEnum(FormStatus, native_enum=False), default=FormStatus.pending, nullable=False, index=True)
    data = Column(JSON, default=dict)
    reminder_count = Column(Integer, default=0, nullable=False)
    last_reminded_at = Column(DateTime, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    due_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    form = relationship("Form", back_populates="submissions")
    contact = relationship("Contact")
    booking = relationship("Booking")


# ── Inventory & Transactions ───────────────────────────────────
class InventoryItem(Base):
    __tablename__ = "inventory_items"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    sku = Column(String(100), nullable=True)
    category = Column(String(100), default="Supplies")
    quantity = Column(Integer, default=0, nullable=False)
    max_quantity = Column(Integer, default=100, nullable=False)
    low_threshold = Column(Integer, default=5, nullable=False)
    unit = Column(String(50), default="units")
    unit_cost = Column(Float, default=0.0, nullable=False)
    notes = Column(Text, default="")
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    transactions = relationship("InventoryTransaction", back_populates="item", cascade="all, delete-orphan")


class InventoryTransaction(Base):
    __tablename__ = "inventory_transactions"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = Column(GUID(), ForeignKey("inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    change_type = Column(String(30), nullable=False)  # restock | usage | adjustment | initial
    quantity_delta = Column(Integer, nullable=False)
    quantity_after = Column(Integer, nullable=False)
    reason = Column(String(255), default="")
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)

    item = relationship("InventoryItem", back_populates="transactions")


# ── Automation Rule & Logs ─────────────────────────────────────
class AutomationRule(Base):
    __tablename__ = "automation_rules"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, default="")
    trigger = Column(String(100), nullable=False, index=True)
    action = Column(String(100), nullable=False)
    channel = Column(String(50), default="email")
    template = Column(String(100), nullable=True)
    config = Column(JSON, default=dict)
    is_active = Column(Boolean, default=True, nullable=False)
    run_count = Column(Integer, default=0, nullable=False)
    last_run_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    logs = relationship("AutomationLog", back_populates="rule", cascade="all, delete-orphan")


class AutomationLog(Base):
    __tablename__ = "automation_logs"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    rule_id = Column(GUID(), ForeignKey("automation_rules.id", ondelete="CASCADE"), nullable=False, index=True)
    contact_id = Column(GUID(), ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True)
    trigger = Column(String(100), default="")
    action = Column(String(100), default="")
    status = Column(String(50), nullable=False)  # success | failed | skipped | unconfigured
    detail = Column(Text, default="")
    metadata_ = Column("metadata", JSON, default=dict)
    triggered_at = Column(DateTime, default=utcnow, nullable=False, index=True)

    rule = relationship("AutomationRule", back_populates="logs")


# ── Workspace Activity Log ─────────────────────────────────────
class ActivityLog(Base):
    __tablename__ = "activity_logs"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_name = Column(String(255), default="System")
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(String(64), nullable=True)
    action = Column(String(100), nullable=False)
    summary = Column(Text, nullable=False)
    metadata_ = Column("metadata", JSON, default=dict)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)


# ── Transactional Outbox (P2) ──────────────────────────────────
class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_status_retry", "status", "next_retry_at"),
    )

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(100), nullable=False, index=True)  # send_email | send_sms | send_invite_email
    idempotency_key = Column(String(255), unique=True, nullable=False, index=True)
    payload = Column(JSON, default=dict, nullable=False)
    status = Column(String(30), default="pending", nullable=False, index=True)  # pending | processing | completed | failed | unconfigured
    attempts = Column(Integer, default=0, nullable=False)
    max_attempts = Column(Integer, default=3, nullable=False)
    next_retry_at = Column(DateTime, default=utcnow, nullable=True, index=True)
    last_error = Column(Text, nullable=True)
    processed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ── Staff Invitations (P3) ─────────────────────────────────────
class StaffInvitation(Base):
    __tablename__ = "staff_invitations"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    workspace_id = Column(GUID(), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True)
    staff_id = Column(GUID(), ForeignKey("staff.id", ondelete="CASCADE"), nullable=True)
    email = Column(String(255), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    title = Column(String(100), default="Staff Member")
    role = Column(String(30), default="staff", nullable=False)  # admin | staff
    permissions = Column(JSON, default=lambda: ["inbox", "bookings"])
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)
    accepted_at = Column(DateTime, nullable=True)
    created_by_id = Column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
