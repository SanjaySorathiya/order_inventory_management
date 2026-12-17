"""Order route registration and T14/T19 transactional workflows."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    Path,
    Request,
    Response,
    status,
)
from fastapi.responses import StreamingResponse

from app.api.deps import (
    AdminUserDependency,
    BearerCredentialsDependency,
    CurrentUserDependency,
    DatabaseSessionDependency,
)
from app.schemas.inventory import MAX_INT64
from app.schemas.orders import (
    OrderCreate,
    OrderRead,
    OrderStatus,
    OrderStatusUpdate,
)
from app.services import notifications
from app.services.auth import decode_access_token
from app.services.persistence import (
    change_order_status_db,
    create_order_db,
    order_detail,
    read_order_db,
)
from app.services.tracking import (
    TERMINAL_ORDER_STATUSES,
    OrderStatusBroadcaster,
    OrderStatusEvent,
    event_payload,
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
    request: Request,
    order_id: OrderId,
    body: OrderStatusUpdate,
    session: DatabaseSessionDependency,
    _admin: AdminUserDependency,
) -> OrderRead:
    previous = await read_order_db(session, order_id)
    previous_version = previous.version
    previous_status = previous.status
    order = await change_order_status_db(session, order_id, body)
    if order.version != previous_version or order.status != previous_status:
        event = OrderStatusEvent(
            order_id=order.id,
            status=order.status,
            version=order.version,
            updated_at=order.updated_at.isoformat(),
        )
        broadcaster: OrderStatusBroadcaster = (
            request.app.state.order_status_broadcaster
        )
        broadcaster.publish(event)
    return OrderRead.model_validate(order_detail(order))


@router.get(
    "/{order_id}/events",
    summary="Track order status",
    description="Live Server-Sent Events stream for an authorized order.",
    responses={
        200: {
            "description": "A live text/event-stream containing snapshots and status changes.",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                }
            },
        },
        403: {"description": "The caller does not own the order."},
        404: {"description": "The order was not found."},
    },
)
async def track_order(
    request: Request,
    order_id: OrderId,
    session: DatabaseSessionDependency,
    current_user: CurrentUserDependency,
    credentials: BearerCredentialsDependency,
) -> StreamingResponse:
    order = await read_order_db(session, order_id)
    if current_user.role != "admin" and order.user_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "You cannot track another user's order."},
        )

    broadcaster: OrderStatusBroadcaster = (
        request.app.state.order_status_broadcaster
    )
    queue = broadcaster.subscribe(order_id)

    snapshot = await read_order_db(session, order_id)
    snapshot_event = OrderStatusEvent(
        order_id=snapshot.id,
        status=snapshot.status,
        version=snapshot.version,
        updated_at=snapshot.updated_at.isoformat(),
    )
    token_payload = decode_access_token(
        request.app.state.settings,
        credentials,
    )
    expires_at = datetime.fromtimestamp(token_payload["exp"], UTC)
    await session.close()

    async def event_stream():
        try:
            yield (
                "event: order.snapshot\n"
                f"data: {json.dumps({**event_payload(snapshot_event)}, separators=(',', ':'))}\n\n"
            )

            if snapshot_event.status in TERMINAL_ORDER_STATUSES:
                return

            last_version = snapshot_event.version
            while True:
                if datetime.now(UTC) >= expires_at:
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield ": heartbeat\n\n"
                    continue

                if event.version <= last_version:
                    continue
                last_version = event.version
                yield (
                    "event: order.status_changed\n"
                    f"data: {json.dumps({**event_payload(event)}, separators=(',', ':'))}\n\n"
                )
                if event.status in TERMINAL_ORDER_STATUSES:
                    return
        finally:
            broadcaster.unsubscribe(order_id, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
