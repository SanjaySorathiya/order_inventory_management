"""Focused T14 transaction and lifecycle contract checks."""

from app.schemas.orders import (
    OrderCreate,
    OrderLineCreate,
    OrderStatus,
    OrderStatusUpdate,
)
from app.services.persistence import LOCAL_TEST_USERNAME


def test_t14_checkout_contract_exposes_no_client_prices_or_owner():
    body = OrderCreate.model_validate(
        {"items": [{"inventory_item_id": 7, "quantity": 3}]}
    )
    dumped = body.model_dump()
    assert dumped == {"items": [{"inventory_item_id": 7, "quantity": 3}]}


def test_t14_duplicate_order_lines_are_merged_before_stock_locking():
    body = OrderCreate.model_validate(
        {
            "items": [
                {"inventory_item_id": 5, "quantity": 2},
                {"inventory_item_id": 5, "quantity": 3},
                {"inventory_item_id": 8, "quantity": 1},
            ]
        }
    )
    assert body.items == [
        OrderLineCreate(inventory_item_id=5, quantity=5),
        OrderLineCreate(inventory_item_id=8, quantity=1),
    ]


def test_t14_temporary_owner_and_status_values_are_explicit():
    assert LOCAL_TEST_USERNAME == "local-tester"
    assert (
        OrderStatusUpdate(status=OrderStatus.CANCELLED).status is OrderStatus.CANCELLED
    )
