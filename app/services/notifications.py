"""Best-effort, in-process order notifications."""

import logging

logger = logging.getLogger("app.notifications")


def send_order_notification(order_id: int, status: str) -> None:
    """Log a notification using immutable identifier and status values."""
    logger.info(
        "order_notification order_id=%d status=%s",
        order_id,
        status,
    )


def send_order_notification_safely(order_id: int, status: str) -> None:
    """Keep notification failures from affecting an already committed order."""
    try:
        send_order_notification(order_id, status)
    except Exception:
        logger.exception(
            "order_notification_failed order_id=%d status=%s",
            order_id,
            status,
        )
