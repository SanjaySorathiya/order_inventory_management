"""PostgreSQL persistence services for T14 inventory and order workflows."""

from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.inventory import InventoryItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.user import User
from app.schemas.inventory import (
    InventoryCreate,
    InventoryPatch,
    InventoryReplace,
)
from app.schemas.orders import OrderCreate, OrderStatus, OrderStatusUpdate

LOCAL_TEST_USERNAME = "local-tester"


def inventory_detail(item: InventoryItem) -> dict:
    return {
        "id": item.id,
        "sku": item.sku,
        "name": item.name,
        "description": item.description,
        "unit_price_minor": item.unit_price_minor,
        "currency": "INR",
        "stock": item.stock,
        "is_active": item.is_active,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def order_detail(order: Order) -> dict:
    return {
        "id": order.id,
        "user_id": order.user_id,
        "status": order.status,
        "currency": order.currency,
        "total_minor": order.total_minor,
        "version": order.version,
        "items": [
            {
                "id": item.id,
                "inventory_item_id": item.inventory_item_id,
                "sku_snapshot": item.sku_snapshot,
                "name_snapshot": item.name_snapshot,
                "quantity": item.quantity,
                "unit_price_minor": item.unit_price_minor,
                "line_total_minor": item.line_total_minor,
            }
            for item in order.items
        ],
        "created_at": order.created_at,
        "updated_at": order.updated_at,
    }


def inventory_not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={
            "code": "inventory_item_not_found",
            "message": "Inventory item was not found.",
        },
    )


def duplicate_sku() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "duplicate_sku",
            "message": "An inventory item already uses this SKU.",
        },
    )


async def list_inventory_db(
    session: AsyncSession,
    *,
    q: str | None,
    in_stock: str | None,
    sort: str,
    direction: str,
    limit: int,
    offset: int,
    include_inactive: bool = False,
) -> dict:
    base: Select = select(InventoryItem)
    count_from: Select = select(func.count()).select_from(InventoryItem)
    if not include_inactive:
        base = base.where(InventoryItem.is_active.is_(True))
        count_from = count_from.where(InventoryItem.is_active.is_(True))
    count_statement = count_from
    if q is not None:
        pattern = f"%{q}%"
        filter_expression = InventoryItem.name.ilike(pattern) | InventoryItem.sku.ilike(
            pattern
        )
        base = base.where(filter_expression)
        count_statement = count_statement.where(filter_expression)
    if in_stock is not None:
        expression = (
            InventoryItem.stock > 0 if in_stock == "true" else InventoryItem.stock == 0
        )
        base = base.where(expression)
        count_statement = count_statement.where(expression)

    column = getattr(InventoryItem, sort)
    base = base.order_by(column.desc() if direction == "desc" else column.asc())
    base = base.limit(limit).offset(offset)
    items = (await session.execute(base)).scalars().all()
    total = (await session.execute(count_statement)).scalar_one()
    return {
        "items": [inventory_detail(item) for item in items],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def read_inventory_db(
    session: AsyncSession,
    item_id: int,
    *,
    include_inactive: bool = False,
) -> InventoryItem:
    statement = select(InventoryItem).where(InventoryItem.id == item_id)
    if not include_inactive:
        statement = statement.where(InventoryItem.is_active.is_(True))
    item = await session.scalar(statement)
    if item is None:
        raise inventory_not_found()
    return item


async def create_inventory_db(
    session: AsyncSession, body: InventoryCreate
) -> InventoryItem:
    item = InventoryItem(
        sku=body.sku,
        name=body.name,
        description=body.description,
        unit_price_minor=body.unit_price_minor,
        stock=body.stock,
        is_active=body.is_active,
    )
    session.add(item)
    try:
        await session.flush()
        await session.commit()
        await session.refresh(item)
        return item
    except IntegrityError as exc:
        await session.rollback()
        if "inventory_items_sku_key" in str(exc) or "uq_inventory_items_sku" in str(
            exc
        ):
            raise duplicate_sku() from exc
        raise HTTPException(
            status_code=409,
            detail={
                "code": "constraint_violation",
                "message": "Write conflicts with database constraints.",
            },
        ) from exc


async def update_inventory_db(
    session: AsyncSession,
    item_id: int,
    body: InventoryReplace | InventoryPatch,
) -> InventoryItem:
    item = await session.scalar(
        select(InventoryItem).where(InventoryItem.id == item_id).with_for_update()
    )
    if item is None:
        await session.rollback()
        raise inventory_not_found()

    changes = body.model_dump(exclude_unset=isinstance(body, InventoryPatch))
    for field, value in changes.items():
        setattr(item, field, value)
    try:
        await session.flush()
        await session.commit()
        await session.refresh(item)
        return item
    except IntegrityError as exc:
        await session.rollback()
        raise duplicate_sku() from exc


async def deactivate_inventory_db(session: AsyncSession, item_id: int) -> None:
    item = await session.scalar(
        select(InventoryItem).where(InventoryItem.id == item_id).with_for_update()
    )
    if item is None:
        await session.rollback()
        raise inventory_not_found()
    item.is_active = False
    await session.flush()
    await session.commit()


async def ensure_local_test_user(session: AsyncSession) -> User:
    user = await session.scalar(
        select(User).where(User.username == LOCAL_TEST_USERNAME)
    )
    if user is not None:
        return user
    user = User(
        username=LOCAL_TEST_USERNAME,
        password_hash="!not-used-in-t14!",
        role="customer",
        is_active=True,
    )
    session.add(user)
    await session.flush()
    return user


async def create_order_db(
    session: AsyncSession,
    body: OrderCreate,
    *,
    owner_id: int | None = None,
) -> Order:
    ids = [line.inventory_item_id for line in body.items]
    inventory = (
        (
            await session.execute(
                select(InventoryItem)
                .where(InventoryItem.id.in_(ids))
                .order_by(InventoryItem.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    by_id = {item.id: item for item in inventory}

    for line in body.items:
        item = by_id.get(line.inventory_item_id)
        if item is None or not item.is_active:
            await session.rollback()
            raise inventory_not_found()
        if item.stock < line.quantity:
            await session.rollback()
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "insufficient_stock",
                    "message": "Requested quantity is unavailable.",
                },
            )

    if owner_id is None:
        user = await ensure_local_test_user(session)
        owner_id = user.id
    order = Order(
        user_id=owner_id,
        status=OrderStatus.PENDING.value,
        currency="INR",
        total_minor=0,
        version=1,
    )
    session.add(order)
    await session.flush()

    total = 0
    for line in body.items:
        item = by_id[line.inventory_item_id]
        line_total = line.quantity * item.unit_price_minor
        total += line_total
        session.add(
            OrderItem(
                order_id=order.id,
                inventory_item_id=item.id,
                quantity=line.quantity,
                sku_snapshot=item.sku,
                name_snapshot=item.name,
                unit_price_minor=item.unit_price_minor,
                line_total_minor=line_total,
            )
        )
        item.stock -= line.quantity
    order.total_minor = total

    try:
        await session.flush()
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "constraint_violation",
                "message": "Write conflicts with database constraints.",
            },
        ) from exc

    loaded = await session.execute(
        select(Order).where(Order.id == order.id).options(selectinload(Order.items))
    )
    return loaded.scalar_one()


async def read_order_db(session: AsyncSession, order_id: int) -> Order:
    order = await session.scalar(
        select(Order).where(Order.id == order_id).options(selectinload(Order.items))
    )
    if order is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "order_not_found", "message": "Order was not found."},
        )
    return order


async def change_order_status_db(
    session: AsyncSession,
    order_id: int,
    body: OrderStatusUpdate,
) -> Order:
    order = await session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.items))
        .with_for_update()
    )
    if order is None:
        await session.rollback()
        raise HTTPException(
            status_code=404,
            detail={"code": "order_not_found", "message": "Order was not found."},
        )

    current = OrderStatus(order.status)
    requested = body.status
    allowed = {
        (OrderStatus.PENDING, OrderStatus.PROCESSING),
        (OrderStatus.PENDING, OrderStatus.CANCELLED),
        (OrderStatus.PROCESSING, OrderStatus.SHIPPED),
        (OrderStatus.PROCESSING, OrderStatus.CANCELLED),
        (OrderStatus.SHIPPED, OrderStatus.DELIVERED),
    }
    if current == requested:
        await session.rollback()
        return order
    if (current, requested) not in allowed:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "invalid_order_transition",
                "message": "The requested order status transition is not allowed.",
            },
        )

    if requested == OrderStatus.CANCELLED:
        ids = sorted({item.inventory_item_id for item in order.items})
        inventory = (
            (
                await session.execute(
                    select(InventoryItem)
                    .where(InventoryItem.id.in_(ids))
                    .order_by(InventoryItem.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        by_id = {item.id: item for item in inventory}
        for line in order.items:
            by_id[line.inventory_item_id].stock += line.quantity

    order.status = requested.value
    order.version += 1
    try:
        await session.flush()
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "constraint_violation",
                "message": "Write conflicts with database constraints.",
            },
        ) from exc
    return order
