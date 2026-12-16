import asyncio

import pytest

from app.services.tracking import (
    TERMINAL_ORDER_STATUSES,
    OrderStatusBroadcaster,
    OrderStatusEvent,
)


@pytest.mark.asyncio
async def test_broadcaster_delivers_only_to_matching_order_subscribers():
    broadcaster = OrderStatusBroadcaster()
    order_queue = broadcaster.subscribe(42)
    other_queue = broadcaster.subscribe(43)
    event = OrderStatusEvent(
        order_id=42,
        status="processing",
        version=2,
        updated_at="2026-12-16T21:48:35Z",
    )

    broadcaster.publish(event)

    assert await asyncio.wait_for(order_queue.get(), timeout=0.1) == event
    assert other_queue.empty()
    broadcaster.unsubscribe(42, order_queue)
    broadcaster.unsubscribe(43, other_queue)


def test_broadcaster_cleans_up_last_subscription():
    broadcaster = OrderStatusBroadcaster()
    queue = broadcaster.subscribe(42)
    assert broadcaster.subscription_count(42) == 1

    broadcaster.unsubscribe(42, queue)

    assert broadcaster.subscription_count(42) == 0
    assert 42 not in broadcaster._subscriptions


def test_tracking_contract_defines_terminal_stream_statuses():
    assert {"delivered", "cancelled"} == TERMINAL_ORDER_STATUSES
