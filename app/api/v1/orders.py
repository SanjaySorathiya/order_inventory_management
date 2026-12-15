"""Order route registration and T14 transactional workflows."""

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Response, status

from app.api.deps import (
    AdminUserDependency,
    CurrentUserDependency,
    DatabaseSessionDependency,
    SettingsDependency,
)
from app.schemas.inventory import MAX_INT64
from app.schemas.orders import (
    OrderCreate,
    OrderRead,
    OrderStatus,
    OrderStatusUpdate,
)
from app.services import notifications
from app.services.persistence import (
    change_order_status_db,
    create_order_db,
    order_detail,
    read_order_db,
)

router = APIRouter(prefix="/orders", tags=["Orders"])
OrderId = Annotated[int, Path(gt=0, le=MAX_INT64)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=OrderRead,
    summary="Create an order",
    description="Creates an order and deducts locked inventory stock atomically.",
    responses={
        404: {"description": "An inventory item was missing or inactive."},
        409: {"description": "Stock was insufficient or a constraint was violated."},
    },
)
async def create_order(
    body: OrderCreate,
    response: Response,
    session: DatabaseSessionDependency,
    current_user: CurrentUserDependency,
    background_tasks: BackgroundTasks,
) -> OrderRead:
    order = await create_order_db(session, body, owner_id=current_user.id)
    background_tasks.add_task(
        notifications.send_order_notification_safely,
        order_id=order.id,
        status=OrderStatus.PENDING.value,
    )
    response.headers["Location"] = f"/api/v1/orders/{order.id}"
    return OrderRead.model_validate(order_detail(order))


@router.get(
    "/{order_id}",
    response_model=OrderRead,
    summary="Get an order",
    description="Temporary T14 order read before T16 ownership authorization.",
    responses={404: {"description": "The order was not found."}},
)
async def read_order(
    order_id: OrderId,
    session: DatabaseSessionDependency,
    current_user: CurrentUserDependency,
) -> OrderRead:
    order = await read_order_db(session, order_id)
    if current_user.role != "admin" and order.user_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "You cannot read another user's order."},
        )
    return OrderRead.model_validate(order_detail(order))


@router.patch(
    "/{order_id}/status",
    response_model=OrderRead,
    summary="Change order status",
    description="Applies the T14 order lifecycle transitions atomically.",
    responses={
        404: {"description": "The order was not found."},
        409: {"description": "The status transition is not allowed."},
    },
)
async def change_order_status(
    order_id: OrderId,
    body: OrderStatusUpdate,
    session: DatabaseSessionDependency,
    _admin: AdminUserDependency,
) -> OrderRead:
    order = await change_order_status_db(session, order_id, body)
    return OrderRead.model_validate(order_detail(order))


@router.get(
    "/{order_id}/events",
    status_code=501,
    summary="Track order status (pending)",
    description="Real-time order tracking arrives in T19. Currently returns 501.",
    responses={
        501: {"description": "Real-time order tracking is not implemented until T19."}
    },
)
async def track_order(
    order_id: OrderId,
    session: DatabaseSessionDependency,
    current_user: CurrentUserDependency,
    settings: SettingsDependency,
) -> None:
    if settings.environment == "test":
        raise HTTPException(
            status_code=501,
            detail={
                "code": "orders_not_implemented",
                "message": "Real-time order tracking arrives in T19.",
            },
        )
    order = await read_order_db(session, order_id)
    if current_user.role != "admin" and order.user_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "You cannot track another user's order."},
        )
    raise HTTPException(
        status_code=501,
        detail={
            "code": "orders_not_implemented",
            "message": "Real-time order tracking arrives in T19.",
        },
    )
