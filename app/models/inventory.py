"""Inventory persistence model."""

from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.order_item import OrderItem


class InventoryItem(TimestampMixin, Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint(
            "unit_price_minor >= 0", name="inventory_unit_price_nonnegative"
        ),
        CheckConstraint("stock >= 0", name="inventory_stock_nonnegative"),
        Index("ix_inventory_items_is_active", "is_active"),
        Index("ix_inventory_items_name", "name"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stock: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)

    order_items: Mapped[list["OrderItem"]] = relationship(
        back_populates="inventory_item",
        passive_deletes=True,
    )
