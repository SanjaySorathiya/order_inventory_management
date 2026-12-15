from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks, Response

from app.api.errors import DomainError
from app.api.v1.orders import create_order
from app.schemas.orders import OrderCreate
from app.services import notifications


@pytest.mark.asyncio
async def test_checkout_schedules_notification_after_committed_order(monkeypatch):
    order = SimpleNamespace(id=42, status="pending")
    monkeypatch.setattr(
        "app.api.v1.orders.create_order_db",
        lambda *args, **kwargs: committed_order(order),
    )
    monkeypatch.setattr(
        "app.api.v1.orders.order_detail",
        lambda value: {
            "id": value.id,
            "user_id": 3,
            "status": "pending",
            "currency": "INR",
            "total_minor": 100,
            "version": 1,
            "items": [
                {
                    "id": 1,
                    "inventory_item_id": 7,
                    "sku_snapshot": "SKU-7",
                    "name_snapshot": "Item",
                    "quantity": 1,
                    "unit_price_minor": 100,
                    "line_total_minor": 100,
                }
            ],
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
        },
    )

    tasks = BackgroundTasks()
    body = OrderCreate.model_validate(
        {"items": [{"inventory_item_id": 7, "quantity": 1}]}
    )
    response = Response()

    result = await create_order(
        body,
        response,
        session=SimpleNamespace(),
        current_user=SimpleNamespace(id=3),
        background_tasks=tasks,
    )

    assert result.id == 42
    assert len(tasks.tasks) == 1
    task = tasks.tasks[0]
    assert task.func is notifications.send_order_notification_safely
    assert task.kwargs == {"order_id": 42, "status": "pending"}
    assert response.headers["Location"] == "/api/v1/orders/42"


@pytest.mark.asyncio
async def test_rolled_back_checkout_schedules_no_notification(monkeypatch):
    async def fail_checkout(*args, **kwargs):
        raise DomainError(
            status_code=409,
            code="insufficient_stock",
            message="Requested quantity is unavailable.",
        )

    monkeypatch.setattr("app.api.v1.orders.create_order_db", fail_checkout)
    tasks = BackgroundTasks()
    body = OrderCreate.model_validate(
        {"items": [{"inventory_item_id": 7, "quantity": 1}]}
    )

    with pytest.raises(DomainError):
        await create_order(
            body,
            Response(),
            session=SimpleNamespace(),
            current_user=SimpleNamespace(id=3),
            background_tasks=tasks,
        )

    assert tasks.tasks == []


def test_notification_task_failure_is_isolated(monkeypatch):
    def fail_notification(order_id: int, status: str) -> None:
        raise RuntimeError("notification unavailable")

    monkeypatch.setattr(
        notifications,
        "send_order_notification",
        fail_notification,
    )

    notifications.send_order_notification_safely(42, "pending")


async def committed_order(order):
    return order
