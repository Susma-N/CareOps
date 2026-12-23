# app/services/activity_service.py
from typing import Optional
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import ActivityLog


async def log_activity(
    db: AsyncSession,
    workspace_id: uuid.UUID,
    entity_type: str,
    action: str,
    summary: str,
    *,
    actor_id: Optional[uuid.UUID] = None,
    actor_name: str = "System",
    entity_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> ActivityLog:
    entry = ActivityLog(
        workspace_id=workspace_id,
        actor_id=actor_id,
        actor_name=actor_name,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        action=action,
        summary=summary,
        metadata_=metadata or {},
    )
    db.add(entry)
    await db.flush()
    return entry
