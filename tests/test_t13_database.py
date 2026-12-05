"""T13 database configuration, metadata, and session lifecycle checks."""

from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.db.queries import order_with_items_statement, user_with_orders_statement
from app.db.session import create_database_engine, create_sessionmaker, get_db
from app.models import InventoryItem, Order, OrderItem, User
from app.models.base import Base


def test_database_settings_are_environment_configurable():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://test:test@localhost/testdb",
        database_echo=True,
        database_pool_size=3,
        database_max_overflow=4,
    )
    assert settings.database_url.endswith("/testdb")
    assert settings.database_echo is True
    assert settings.database_pool_size == 3
    assert settings.database_max_overflow == 4


def test_engine_and_sessionmaker_use_async_postgresql_configuration():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://test:test@localhost/testdb",
    )
    engine = create_database_engine(settings)
    session_factory = create_sessionmaker(engine)

    assert engine.dialect.name == "postgresql"
    assert session_factory.kw["expire_on_commit"] is False
    assert session_factory.kw["autoflush"] is False


def test_model_metadata_contains_all_persistence_tables():
    assert set(Base.metadata.tables) >= {
        "users",
        "inventory_items",
        "orders",
        "order_items",
    }
    assert "id" in {column.name for column in User.__table__.primary_key.columns}
    assert "id" in {
        column.name for column in InventoryItem.__table__.primary_key.columns
    }
    assert "id" in {column.name for column in Order.__table__.primary_key.columns}
    assert "id" in {column.name for column in OrderItem.__table__.primary_key.columns}


def test_explicit_load_queries_include_relationship_loading():
    order_statement = order_with_items_statement(1)
    user_statement = user_with_orders_statement(1)
    assert len(order_statement._with_options) == 2
    assert len(user_statement._with_options) == 1


class _FakeSession:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.rollback_count = 0
        self.close_count = 0

    def in_transaction(self) -> bool:
        return False

    async def rollback(self) -> None:
        self.rollback_count += 1

    async def close(self) -> None:
        self.close_count += 1


class _FakeSessionFactory:
    def __init__(self, session: _FakeSession) -> None:
        self.session = session

    def __call__(self):
        return _FactoryContext(self.session)


class _FactoryContext:
    def __init__(self, session: _FakeSession) -> None:
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, exc_type, exc, traceback):
        return False


@pytest.mark.asyncio
async def test_get_db_closes_session_after_success():
    session = _FakeSession()
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(db_session_factory=_FakeSessionFactory(session))
        )
    )
    generator = get_db(request)
    yielded = await anext(generator)
    assert yielded is session
    with pytest.raises(StopAsyncIteration):
        await anext(generator)
    assert session.close_count == 1


@pytest.mark.asyncio
async def test_get_db_rolls_back_and_closes_on_exception():
    session = _FakeSession()
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(db_session_factory=_FakeSessionFactory(session))
        )
    )
    generator = get_db(request)
    yielded = await anext(generator)
    assert yielded is session
    with pytest.raises(RuntimeError):
        await generator.athrow(RuntimeError("handler failed"))
    assert session.rollback_count == 1
    assert session.close_count == 1
