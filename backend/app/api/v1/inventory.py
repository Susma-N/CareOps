# app/api/v1/inventory.py
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import case, desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.pagination import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, normalize_pagination, pagination_meta
from app.core.security import require_workspace, require_workspace_roles
from app.models.models import InventoryItem, InventoryTransaction, utcnow
from app.schemas.schemas import InventoryAdjustRequest, InventoryCreate, InventoryUpdate
from app.services.activity_service import log_activity
from app.services.automation_service import AutomationTrigger, fire_automation

router = APIRouter()


def compute_stock_status(qty: int, threshold: int) -> str:
    if qty <= 0 or qty <= max(1, threshold // 2):
        return "critical"
    if qty <= threshold:
        return "low"
    return "ok"


def serialize_item(item: InventoryItem) -> dict:
    return {
        "id": str(item.id),
        "name": item.name,
        "sku": item.sku or "",
        "category": item.category or "Supplies",
        "quantity": item.quantity,
        "max_quantity": item.max_quantity,
        "low_threshold": item.low_threshold,
        "unit": item.unit,
        "unit_cost": float(item.unit_cost or 0),
        "notes": item.notes or "",
        "status": compute_stock_status(item.quantity, item.low_threshold),
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


@router.get("")
async def list_inventory(
    search: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    p, ps, offset = normalize_pagination(page, page_size)
    stmt = select(InventoryItem).where(InventoryItem.workspace_id == ws.id)
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(InventoryItem.name.ilike(pat) | InventoryItem.category.ilike(pat))
    items = (await db.scalars(stmt.order_by(InventoryItem.name.asc()))).all()
    serialized = [serialize_item(i) for i in items]
    low_count = sum(1 for x in serialized if x["status"] == "low")
    critical_count = sum(1 for x in serialized if x["status"] == "critical")
    if status_filter and status_filter != "all":
        serialized = [x for x in serialized if x["status"] == status_filter]
    filtered_total = len(serialized)
    page_items = serialized[offset : offset + ps]
    return {
        "items": page_items,
        "total": len(items),
        "low_stock_count": low_count + critical_count,
        "critical_count": critical_count,
        "pagination": pagination_meta(filtered_total, p, ps),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def add_item(
    data: InventoryCreate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    item = InventoryItem(workspace_id=ws.id, **data.model_dump())
    db.add(item)
    await db.flush()
    db.add(
        InventoryTransaction(
            workspace_id=ws.id,
            item_id=item.id,
            user_id=user.id,
            change_type="initial",
            quantity_delta=item.quantity,
            quantity_after=item.quantity,
            reason="Initial stock entry",
        )
    )
    if item.quantity <= item.low_threshold:
        await fire_automation(
            db,
            ws.id,
            AutomationTrigger.INVENTORY_LOW,
            {
                "item_id": str(item.id),
                "item_name": item.name,
                "quantity": item.quantity,
                "threshold": item.low_threshold,
                "alert_message": f"{item.name} is low ({item.quantity} {item.unit} remaining, threshold {item.low_threshold}).",
            },
        )
    await log_activity(
        db, ws.id, "inventory", "created",
        f"Added inventory item '{item.name}' ({item.quantity} {item.unit}).",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(item.id),
    )
    await db.flush()
    return serialize_item(item)


@router.patch("/{item_id}")
async def update_item(
    item_id: str,
    data: InventoryUpdate,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        iid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid item ID")
    item = await db.scalar(
        select(InventoryItem).where(InventoryItem.id == iid, InventoryItem.workspace_id == ws.id)
    )
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(item, k, v)
    item.updated_at = utcnow()
    await db.flush()
    return serialize_item(item)


@router.post("/{item_id}/adjust")
async def adjust_stock(
    item_id: str,
    data: InventoryAdjustRequest,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    user, ws = ctx
    try:
        iid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid item ID")

    now = utcnow()
    # Atomic conditional UPDATE prevents lost updates and negative stock under concurrency
    new_qty_expr = InventoryItem.quantity + data.quantity_delta
    stmt = (
        update(InventoryItem)
        .where(
            InventoryItem.id == iid,
            InventoryItem.workspace_id == ws.id,
            new_qty_expr >= 0,
        )
        .values(
            quantity=new_qty_expr,
            max_quantity=case(
                (new_qty_expr > InventoryItem.max_quantity, new_qty_expr),
                else_=InventoryItem.max_quantity,
            ),
            updated_at=now,
        )
        .returning(InventoryItem.quantity)
    )
    updated_qty = (await db.execute(stmt)).scalar_one_or_none()
    if updated_qty is None:
        exists = await db.scalar(
            select(InventoryItem.id).where(InventoryItem.id == iid, InventoryItem.workspace_id == ws.id)
        )
        if not exists:
            raise HTTPException(status_code=404, detail="Inventory item not found")
        raise HTTPException(status_code=400, detail="Stock quantity cannot drop below zero")

    # Refresh item in session to return accurate updated fields
    item = await db.scalar(
        select(InventoryItem)
        .where(InventoryItem.id == iid, InventoryItem.workspace_id == ws.id)
        .execution_options(populate_existing=True)
    )
    new_qty = int(updated_qty)

    tx = InventoryTransaction(
        workspace_id=ws.id,
        item_id=item.id,
        user_id=user.id,
        change_type=data.change_type,
        quantity_delta=data.quantity_delta,
        quantity_after=new_qty,
        reason=data.reason or data.change_type.title(),
    )
    db.add(tx)
    # If inserting tx fails, get_db() rolls back the atomic UPDATE as well
    await db.flush()

    automation_results = []
    if new_qty <= item.low_threshold:
        automation_results = await fire_automation(
            db,
            ws.id,
            AutomationTrigger.INVENTORY_LOW,
            {
                "item_id": str(item.id),
                "item_name": item.name,
                "quantity": new_qty,
                "threshold": item.low_threshold,
                "alert_message": f"{item.name} dropped to {new_qty} {item.unit} (threshold {item.low_threshold}).",
            },
        )

    await log_activity(
        db, ws.id, "inventory", data.change_type,
        f"{item.name} adjusted by {data.quantity_delta:+d} → {new_qty} {item.unit}.",
        actor_id=user.id, actor_name=user.full_name, entity_id=str(item.id),
    )
    return {**serialize_item(item), "automation_results": automation_results}


@router.get("/{item_id}/transactions")
async def list_item_transactions(
    item_id: str,
    ctx=Depends(require_workspace),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        iid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid item ID")
    item = await db.scalar(
        select(InventoryItem).where(InventoryItem.id == iid, InventoryItem.workspace_id == ws.id)
    )
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    rows = (
        await db.scalars(
            select(InventoryTransaction)
            .where(InventoryTransaction.item_id == iid, InventoryTransaction.workspace_id == ws.id)
            .order_by(desc(InventoryTransaction.created_at))
            .limit(50)
        )
    ).all()
    return {
        "transactions": [
            {
                "id": str(t.id),
                "item_id": str(t.item_id),
                "change_type": t.change_type,
                "quantity_delta": t.quantity_delta,
                "quantity_after": t.quantity_after,
                "reason": t.reason,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ]
    }


@router.get("/alerts")
async def get_alerts(ctx=Depends(require_workspace), db: AsyncSession = Depends(get_db)):
    _, ws = ctx
    items = (await db.scalars(select(InventoryItem).where(InventoryItem.workspace_id == ws.id))).all()
    alerts = []
    for item in items:
        st = compute_stock_status(item.quantity, item.low_threshold)
        if st in ("low", "critical"):
            alerts.append({
                "item_id": str(item.id),
                "item": item.name,
                "quantity": item.quantity,
                "threshold": item.low_threshold,
                "unit": item.unit,
                "severity": st,
            })
    return {"alerts": alerts, "total": len(alerts)}


@router.delete("/{item_id}")
async def delete_item(
    item_id: str,
    ctx=Depends(require_workspace_roles("owner", "admin")),
    db: AsyncSession = Depends(get_db),
):
    _, ws = ctx
    try:
        iid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid item ID")
    item = await db.scalar(
        select(InventoryItem).where(InventoryItem.id == iid, InventoryItem.workspace_id == ws.id)
    )
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    await db.delete(item)
    await db.flush()
    return {"deleted": True, "id": item_id}
