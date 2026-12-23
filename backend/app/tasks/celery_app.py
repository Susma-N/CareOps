"""
Celery background task & Beat schedule configuration.
Reads broker/backend URL exclusively from app.core.config.settings.REDIS_URL.
"""
import asyncio
from datetime import timedelta
import logging

from app.core.config import settings

logger = logging.getLogger(__name__)

try:
    from celery import Celery
    from celery.schedules import crontab

    broker_url = settings.REDIS_URL or "redis://localhost:6379/0"
    celery_app = Celery("careops", broker=broker_url, backend=broker_url)
    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        beat_schedule={
            "dispatch-outbox-every-minute": {
                "task": "careops.process_outbox",
                "schedule": 60.0,
            },
            "send-24h-booking-reminders": {
                "task": "careops.send_due_reminders",
                "schedule": crontab(minute="*/15"),
            },
        },
    )

    def _run_with_fresh_session(coro_fn):
        """Run an async DB coroutine safely inside Celery prefork workers with NullPool."""
        async def _wrapper():
            from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
            from sqlalchemy.pool import NullPool

            worker_engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool, echo=False)
            worker_session_factory = async_sessionmaker(worker_engine, class_=AsyncSession, expire_on_commit=False)
            try:
                return await coro_fn(worker_session_factory)
            finally:
                await worker_engine.dispose()

        return asyncio.run(_wrapper())

    @celery_app.task(
        name="careops.process_outbox",
        autoretry_for=(Exception,),
        retry_backoff=True,
        retry_kwargs={"max_retries": 3},
    )
    def process_outbox_task():
        from app.services.outbox_service import dispatch_pending_outbox

        async def _run(session_factory):
            return await dispatch_pending_outbox(limit=25, session_factory=session_factory)

        return _run_with_fresh_session(_run)

    @celery_app.task(
        name="careops.send_due_reminders",
        autoretry_for=(Exception,),
        retry_backoff=True,
        retry_kwargs={"max_retries": 3},
    )
    def send_due_reminders():
        """Idempotent scan for upcoming bookings inside the next 24h UTC window."""
        async def _run(session_factory):
            from sqlalchemy import select
            from app.core.timezone_utils import utc_now_naive, utc_to_local
            from app.models.models import Booking, BookingStatus, Contact, Service, Workspace
            from app.services.automation_service import AutomationTrigger, fire_automation

            now = utc_now_naive()
            window_end = now + timedelta(hours=24)
            async with session_factory() as db:
                rows = (
                    await db.execute(
                        select(Booking, Contact, Service, Workspace)
                        .join(Contact, Booking.contact_id == Contact.id)
                        .join(Service, Booking.service_id == Service.id)
                        .join(Workspace, Booking.workspace_id == Workspace.id)
                        .where(
                            Booking.status.in_([BookingStatus.confirmed, BookingStatus.pending]),
                            Booking.reminder_sent_at.is_(None),
                            Booking.scheduled_at >= now,
                            Booking.scheduled_at <= window_end,
                        )
                    )
                ).all()
                count = 0
                for b, c, s, w in rows:
                    local_dt = utc_to_local(b.scheduled_at, w.timezone)
                    b.reminder_sent_at = now
                    await fire_automation(
                        db,
                        w.id,
                        AutomationTrigger.BOOKING_REMINDER,
                        {
                            "contact_id": str(c.id),
                            "booking_id": str(b.id),
                            "idempotency_prefix": f"booking_reminder:{b.id}",
                            "name": c.name,
                            "email": c.email,
                            "phone": c.phone,
                            "service_name": s.name,
                            "date": local_dt.strftime("%Y-%m-%d"),
                            "time": local_dt.strftime("%H:%M"),
                            "workspace_name": w.name,
                        },
                    )
                    count += 1
                await db.commit()
                return {"reminders_enqueued": count}

        return _run_with_fresh_session(_run)

except ImportError:
    celery_app = None
    logger.info("Celery not installed; background worker disabled for local mode.")
