"""Process-local SSE subscriptions for committed order status transitions."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

TERMINAL_ORDER_STATUSES = frozenset({"delivered", "cancelled"})


@dataclass(frozen=True)
class OrderStatusEvent:
    order_id: int
    status: str
    version: int
    updated_at: str


class OrderStatusBroadcaster:
    def __init__(self) -> None:
        self._subscriptions: dict[int, set[asyncio.Queue[OrderStatusEvent]]] = (
            defaultdict(set)
        )

    def subscribe(
        self, order_id: int
    ) -> asyncio.Queue[OrderStatusEvent]:
        queue: asyncio.Queue[OrderStatusEvent] = asyncio.Queue(maxsize=100)
        self._subscriptions[order_id].add(queue)
        return queue

    def unsubscribe(
        self, order_id: int, queue: asyncio.Queue[OrderStatusEvent]
    ) -> None:
        queues = self._subscriptions.get(order_id)
        if queues is None:
            return
        queues.discard(queue)
        if not queues:
            del self._subscriptions[order_id]

    def publish(self, event: OrderStatusEvent) -> None:
        for queue in tuple(self._subscriptions.get(event.order_id, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                queue.put_nowait(event)

    def subscription_count(self, order_id: int) -> int:
        return len(self._subscriptions.get(order_id, ()))


def event_payload(event: OrderStatusEvent) -> dict[str, Any]:
    return {
        "order_id": event.order_id,
        "status": event.status,
        "version": event.version,
        "updated_at": event.updated_at,
    }
