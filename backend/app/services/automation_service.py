# app/services/automation_service.py
"""
CareOps Automation Engine — database-backed, event-driven, transactional outbox.
External provider calls (email/SMS) are enqueued inside the DB transaction into `outbox_events`
so slow third-party requests NEVER block database connections.
"""
from enum import Enum
import logging
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.models import (
    AutomationLog,
    AutomationRule,
    Contact,
    Integration,
    Message,
    MessageChannel,
    MessageDirection,
    utcnow,
)
from app.services.outbox_service import enqueue_outbox_event

logger = logging.getLogger(__name__)


class AutomationTrigger(str, Enum):
    CONTACT_CREATED = "contact_created"
    BOOKING_CREATED = "booking_created"
    BOOKING_CONFIRMED = "booking_confirmed"
    BOOKING_REMINDER = "booking_reminder_24h"
    BOOKING_COMPLETED = "booking_completed"
    BOOKING_CANCELLED = "booking_cancelled"
    FORM_SENT = "form_sent"
    FORM_OVERDUE = "form_pending_3_days"
    INVENTORY_LOW = "inventory_below_threshold"
    STAFF_REPLIED = "staff_reply_sent"


class AutomationAction(str, Enum):
    SEND_EMAIL = "send_email"
    SEND_SMS = "send_sms"
    PAUSE_AUTOMATION = "pause_automation"
    CREATE_ALERT = "create_alert"
    SEND_FORM = "send_form_link"


DEFAULT_RULE_DEFINITIONS = [
    {
        "name": "Welcome New Contact",
        "description": "Send a welcome message when a new contact submits a form or is added.",
        "trigger": AutomationTrigger.CONTACT_CREATED.value,
        "action": AutomationAction.SEND_EMAIL.value,
        "channel": "email",
        "template": "welcome",
        "is_active": True,
    },
    {
        "name": "Booking Received",
        "description": "Send acknowledgement details immediately after a booking is created.",
        "trigger": AutomationTrigger.BOOKING_CREATED.value,
        "action": AutomationAction.SEND_EMAIL.value,
        "channel": "email",
        "template": "booking_confirmation",
        "is_active": True,
    },
    {
        "name": "Booking Confirmed",
        "description": "Send confirmation message when a booking is marked confirmed.",
        "trigger": AutomationTrigger.BOOKING_CONFIRMED.value,
        "action": AutomationAction.SEND_EMAIL.value,
        "channel": "email",
        "template": "booking_confirmed",
        "is_active": True,
    },
    {
        "name": "Booking Cancelled",
        "description": "Notify customer when a booking is cancelled.",
        "trigger": AutomationTrigger.BOOKING_CANCELLED.value,
        "action": AutomationAction.SEND_EMAIL.value,
        "channel": "email",
        "template": "booking_cancelled",
        "is_active": True,
    },
    {
        "name": "Dispatch Intake Form",
        "description": "Queue post-booking intake forms automatically after a new booking.",
        "trigger": AutomationTrigger.BOOKING_CREATED.value,
        "action": AutomationAction.SEND_FORM.value,
        "channel": "email",
        "template": "intake_form",
        "is_active": True,
    },
    {
        "name": "24h Appointment Reminder",
        "description": "Send an SMS reminder 24 hours before a scheduled appointment.",
        "trigger": AutomationTrigger.BOOKING_REMINDER.value,
        "action": AutomationAction.SEND_SMS.value,
        "channel": "sms",
        "template": "reminder",
        "is_active": True,
    },
    {
        "name": "Overdue Form Reminder",
        "description": "Nudge customer when a required form remains incomplete.",
        "trigger": AutomationTrigger.FORM_OVERDUE.value,
        "action": AutomationAction.SEND_EMAIL.value,
        "channel": "email",
        "template": "form_reminder",
        "is_active": True,
    },
    {
        "name": "Low Inventory Alert",
        "description": "Create an operational alert when stock falls below threshold.",
        "trigger": AutomationTrigger.INVENTORY_LOW.value,
        "action": AutomationAction.CREATE_ALERT.value,
        "channel": "system",
        "template": "low_stock_alert",
        "is_active": True,
    },
    {
        "name": "Pause on Staff Reply",
        "description": "Automatically pause automated outreach for a contact after staff replies manually.",
        "trigger": AutomationTrigger.STAFF_REPLIED.value,
        "action": AutomationAction.PAUSE_AUTOMATION.value,
        "channel": "system",
        "template": None,
        "is_active": True,
    },
    {
        "name": "Post-Session Thank You",
        "description": "Send a thank-you email after an appointment is marked completed.",
        "trigger": AutomationTrigger.BOOKING_COMPLETED.value,
        "action": AutomationAction.SEND_EMAIL.value,
        "channel": "email",
        "template": "thank_you",
        "is_active": False,
    },
]

EMAIL_TEMPLATES = {
    "welcome": {
        "subject": "Welcome to {workspace_name}!",
        "body": (
            "Hi {name},\n\nThanks for reaching out to {workspace_name}! "
            "We've received your details and our team will be in touch shortly.\n\n"
            "You can book an appointment anytime here: {booking_url}\n\n"
            "Warm regards,\n{workspace_name}"
        ),
    },
    "booking_confirmation": {
        "subject": "Booking received: {service_name} at {workspace_name}",
        "body": (
            "Hi {name},\n\nYour {service_name} request for {date} at {time} "
            "has been received by {workspace_name}.\n\nLocation: {location}\n"
            "Duration: {duration} minutes\n\nSee you soon!\n{workspace_name}"
        ),
    },
    "booking_confirmed": {
        "subject": "Appointment confirmed: {service_name} at {workspace_name}",
        "body": (
            "Hi {name},\n\nGreat news! Your {service_name} appointment on {date} at {time} "
            "is confirmed.\n\nLocation: {location}\nDuration: {duration} minutes\n\n{workspace_name}"
        ),
    },
    "booking_cancelled": {
        "subject": "Appointment cancelled: {service_name} at {workspace_name}",
        "body": (
            "Hi {name},\n\nYour {service_name} appointment scheduled for {date} at {time} "
            "has been cancelled. Reply if you'd like to reschedule.\n\n{workspace_name}"
        ),
    },
    "reminder": {
        "subject": "Reminder: Your appointment at {workspace_name}",
        "body": (
            "Hi {name},\n\nFriendly reminder about your {service_name} appointment "
            "on {date} at {time}. Reply if you need to reschedule.\n\n{workspace_name}"
        ),
    },
    "form_reminder": {
        "subject": "Action needed: Please complete your {form_name}",
        "body": (
            "Hi {name},\n\nPlease complete your {form_name} before your upcoming visit "
            "with {workspace_name}.\n\nThank you!\n{workspace_name}"
        ),
    },
    "intake_form": {
        "subject": "Pre-visit form from {workspace_name}",
        "body": (
            "Hi {name},\n\nWe've prepared your pre-visit form for your upcoming "
            "{service_name} appointment. Please complete it at your convenience.\n\n{workspace_name}"
        ),
    },
    "thank_you": {
        "subject": "Thank you for visiting {workspace_name}!",
        "body": (
            "Hi {name},\n\nThank you for your {service_name} session! "
            "We'd love to see you again soon.\n\nWith care,\n{workspace_name}"
        ),
    },
}


async def ensure_default_rules(db: AsyncSession, workspace_id: uuid.UUID) -> list[AutomationRule]:
    existing = list(
        (await db.scalars(select(AutomationRule).where(AutomationRule.workspace_id == workspace_id))).all()
    )
    existing_keys = {(r.trigger, r.action, r.template) for r in existing}
    created = []
    for defn in DEFAULT_RULE_DEFINITIONS:
        key = (defn["trigger"], defn["action"], defn["template"])
        if key in existing_keys:
            continue
        rule = AutomationRule(
            workspace_id=workspace_id,
            name=defn["name"],
            description=defn["description"],
            trigger=defn["trigger"],
            action=defn["action"],
            channel=defn["channel"],
            template=defn["template"],
            is_active=defn["is_active"],
            config={},
        )
        db.add(rule)
        created.append(rule)
    if created:
        await db.flush()
    return existing + created


def render_template(template_key: Optional[str], ctx: dict) -> tuple[str, str]:
    tpl = EMAIL_TEMPLATES.get(template_key or "", {
        "subject": "Update from {workspace_name}",
        "body": "Hi {name}, you have a new update from {workspace_name}.",
    })
    safe_ctx = {
        "name": ctx.get("name") or "there",
        "workspace_name": ctx.get("workspace_name") or "CareOps",
        "service_name": ctx.get("service_name") or "appointment",
        "date": ctx.get("date") or "upcoming date",
        "time": ctx.get("time") or "scheduled time",
        "location": ctx.get("location") or "Office",
        "duration": ctx.get("duration") or 60,
        "booking_url": ctx.get("booking_url") or "",
        "form_name": ctx.get("form_name") or "intake form",
    }
    return tpl["subject"].format(**safe_ctx), tpl["body"].format(**safe_ctx)


async def _is_channel_configured(db: AsyncSession, workspace_id: uuid.UUID, int_type: str) -> bool:
    if int_type == "email" and settings.email_configured:
        return True
    if int_type == "sms" and settings.sms_configured:
        return True
    integ = await db.scalar(
        select(Integration.id).where(
            Integration.workspace_id == workspace_id,
            Integration.type == int_type,
            Integration.is_active == True,
            Integration.is_configured == True,
        )
    )
    return integ is not None


async def fire_automation(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    trigger: AutomationTrigger | str,
    context: dict,
) -> list[dict]:
    """
    Evaluate active AutomationRule rows for this workspace & trigger.
    Outbound emails/SMS are persisted to `outbox_events` (zero network I/O inside DB tx).
    """
    trigger_val = trigger.value if isinstance(trigger, AutomationTrigger) else str(trigger)
    rules = (
        await db.scalars(
            select(AutomationRule).where(
                AutomationRule.workspace_id == workspace_id,
                AutomationRule.trigger == trigger_val,
                AutomationRule.is_active == True,
            )
        )
    ).all()
    if not rules:
        return []

    contact: Optional[Contact] = None
    contact_id_raw = context.get("contact_id")
    if contact_id_raw:
        cid = contact_id_raw if isinstance(contact_id_raw, uuid.UUID) else uuid.UUID(str(contact_id_raw))
        contact = await db.scalar(
            select(Contact).where(Contact.id == cid, Contact.workspace_id == workspace_id)
        )

    idem_prefix = context.get("idempotency_prefix") or f"{trigger_val}:{uuid.uuid4().hex[:12]}"
    results = []
    for rule in rules:
        # Pause check (never skip the pause rule itself)
        if (
            contact
            and contact.automation_paused
            and rule.action != AutomationAction.PAUSE_AUTOMATION.value
        ):
            detail = "Automation is paused for this contact after manual staff reply."
            db.add(
                AutomationLog(
                    workspace_id=workspace_id,
                    rule_id=rule.id,
                    contact_id=contact.id,
                    trigger=trigger_val,
                    action=rule.action,
                    status="skipped",
                    detail=detail,
                    metadata_={"contact_name": contact.name},
                )
            )
            results.append({"rule": rule.name, "action": rule.action, "status": "skipped", "detail": detail})
            continue

        status_str = "success"
        detail = ""
        # Minimize PII stored in AutomationLog metadata
        safe_meta = {
            k: str(v) if isinstance(v, uuid.UUID) else v
            for k, v in context.items()
            if k in ("contact_id", "booking_id", "item_id", "item_name", "form_name", "service_name", "date", "time", "name", "contact_name")
        }
        if contact:
            safe_meta.setdefault("contact_name", contact.name)

        try:
            if rule.action in (AutomationAction.SEND_EMAIL.value, AutomationAction.SEND_FORM.value):
                to_email = context.get("email") or (contact.email if contact else "")
                subject, body = render_template(rule.template, context)
                if not to_email:
                    status_str = "skipped"
                    detail = "No recipient email address on contact."
                else:
                    configured = await _is_channel_configured(db, workspace_id, "email")
                    delivery = "pending" if configured else "unconfigured"
                    msg = None
                    if contact:
                        msg = Message(
                            workspace_id=workspace_id,
                            contact_id=contact.id,
                            direction=MessageDirection.automated,
                            channel=MessageChannel.email,
                            subject=subject,
                            content=body,
                            delivery_status="queued" if configured else "unconfigured",
                            is_automated=True,
                            is_read=True,
                            metadata_={"automation_rule": rule.name, "template": rule.template},
                        )
                        db.add(msg)
                        await db.flush()

                    log_row = AutomationLog(
                        workspace_id=workspace_id,
                        rule_id=rule.id,
                        contact_id=contact.id if contact else None,
                        trigger=trigger_val,
                        action=rule.action,
                        status="queued" if configured else "unconfigured",
                        detail=(
                            "Queued in transactional outbox for email delivery."
                            if configured
                            else "Email integration not configured. Set SENDGRID_API_KEY and SENDGRID_FROM_EMAIL (or configure in Settings)."
                        ),
                        metadata_=safe_meta,
                    )
                    db.add(log_row)
                    await db.flush()

                    if configured:
                        await enqueue_outbox_event(
                            db,
                            workspace_id,
                            "send_email",
                            f"{idem_prefix}:{rule.id}",
                            {
                                "to": to_email,
                                "subject": subject,
                                "body": body,
                                "from_name": context.get("workspace_name") or settings.SENDGRID_FROM_NAME,
                                "message_id": str(msg.id) if msg else None,
                                "automation_log_id": str(log_row.id),
                            },
                        )
                    rule.run_count = (rule.run_count or 0) + 1
                    rule.last_run_at = utcnow()
                    results.append({"rule": rule.name, "action": rule.action, "status": log_row.status, "detail": log_row.detail})
                    continue

            elif rule.action == AutomationAction.SEND_SMS.value:
                to_phone = context.get("phone") or (contact.phone if contact else "")
                _, body = render_template(rule.template, context)
                if not to_phone:
                    status_str = "skipped"
                    detail = "No recipient phone number on contact."
                else:
                    configured = await _is_channel_configured(db, workspace_id, "sms")
                    msg = None
                    if contact:
                        msg = Message(
                            workspace_id=workspace_id,
                            contact_id=contact.id,
                            direction=MessageDirection.automated,
                            channel=MessageChannel.sms,
                            content=body,
                            delivery_status="queued" if configured else "unconfigured",
                            is_automated=True,
                            is_read=True,
                            metadata_={"automation_rule": rule.name, "template": rule.template},
                        )
                        db.add(msg)
                        await db.flush()

                    log_row = AutomationLog(
                        workspace_id=workspace_id,
                        rule_id=rule.id,
                        contact_id=contact.id if contact else None,
                        trigger=trigger_val,
                        action=rule.action,
                        status="queued" if configured else "unconfigured",
                        detail=(
                            "Queued in transactional outbox for SMS delivery."
                            if configured
                            else "SMS integration not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_PHONE_NUMBER."
                        ),
                        metadata_=safe_meta,
                    )
                    db.add(log_row)
                    await db.flush()

                    if configured:
                        await enqueue_outbox_event(
                            db,
                            workspace_id,
                            "send_sms",
                            f"{idem_prefix}:{rule.id}",
                            {
                                "to": to_phone,
                                "body": body,
                                "message_id": str(msg.id) if msg else None,
                                "automation_log_id": str(log_row.id),
                            },
                        )
                    rule.run_count = (rule.run_count or 0) + 1
                    rule.last_run_at = utcnow()
                    results.append({"rule": rule.name, "action": rule.action, "status": log_row.status, "detail": log_row.detail})
                    continue

            elif rule.action == AutomationAction.PAUSE_AUTOMATION.value:
                if contact:
                    contact.automation_paused = True
                    status_str = "success"
                    detail = f"Paused automated outreach for {contact.name}."
                else:
                    status_str = "skipped"
                    detail = "No contact provided to pause."

            elif rule.action == AutomationAction.CREATE_ALERT.value:
                status_str = "success"
                detail = context.get("alert_message") or f"Alert triggered by {rule.name}."

            else:
                status_str = "skipped"
                detail = f"Unsupported action type: {rule.action}"

        except Exception as exc:
            logger.error(f"Automation rule '{rule.name}' failed: {type(exc).__name__}")
            status_str = "failed"
            detail = "Internal automation error"

        if status_str == "success":
            rule.run_count = (rule.run_count or 0) + 1
            rule.last_run_at = utcnow()
        db.add(
            AutomationLog(
                workspace_id=workspace_id,
                rule_id=rule.id,
                contact_id=contact.id if contact else None,
                trigger=trigger_val,
                action=rule.action,
                status=status_str,
                detail=detail,
                metadata_=safe_meta,
            )
        )
        results.append({"rule": rule.name, "action": rule.action, "status": status_str, "detail": detail})

    await db.flush()
    return results
