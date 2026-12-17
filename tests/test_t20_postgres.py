"""Optional live-PostgreSQL T20 concurrency gate."""

import asyncio
import os

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.errors import DomainError
from app.core.config import Settings
from app.db.session import create_database_engine
from app.models.base import Base
from app.models.inventory import InventoryItem
from app.models.user import User
from app.schemas.orders import OrderCreate, OrderLineCreate
from app.services.persistence import create_order_db

pytestmark = pytest.mark.asyncio


@pytest.mark.skipif(
    not os.environ.get("OIM_DATABASE_URL"),
    reason="Set OIM_DATABASE_URL to a disposable PostgreSQL database",
)
async def test_two_concurrent_checkouts_cannot_oversell() -> None:
    settings = Settings(
        _env_file=None,
        environment="test",
        database_url=os.environ["OIM_DATABASE_URL"],
    )
    engine = create_database_engine(settings)
    session_factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        user = User(
            username="t20-concurrency",
            password_hash="!not-used!",
            role="customer",
            is_active=True,
        )
        item = InventoryItem(
            sku="T20-STOCK",
            name="T20 concurrent checkout",
            unit_price_minor=100,
            stock=10,
            is_active=True,
        )
        session.add_all([user, item])
        await session.commit()
        await session.refresh(user)
        await session.refresh(item)
        user_id = user.id
        item_id = item.id

    body = OrderCreate(items=[OrderLineCreate(inventory_item_id=item_id, quantity=6)])

    async def checkout() -> None:
        async with session_factory() as session:
            await create_order_db(session, body, owner_id=user_id)

    results = await asyncio.gather(checkout(), checkout(), return_exceptions=True)
    successes = [result for result in results if result is None]
    rejected = [result for result in results if isinstance(result, DomainError)]

    assert len(successes) == 1
    assert len(rejected) == 1
    assert rejected[0].status_code == 409
    assert rejected[0].code == "insufficient_stock"

    async with session_factory() as session:
        item = await session.get(InventoryItem, item_id)
        assert item is not None
        assert item.stock == 4

    await engine.dispose()
