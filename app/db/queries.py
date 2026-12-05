"""Explicit relationship-loading query shapes."""

from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.models.order import Order
from app.models.user import User


def order_with_items_statement(order_id: int):
    return (
        select(Order)
        .where(Order.id == order_id)
        .options(selectinload(Order.items), joinedload(Order.owner))
    )


def user_with_orders_statement(user_id: int):
    return select(User).where(User.id == user_id).options(selectinload(User.orders))
