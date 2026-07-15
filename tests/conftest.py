"""Общие фикстуры: тестовая БД (in-memory SQLite), HTTP-клиент, роли, магазины."""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.deps import get_config
from app.config import Settings
from app.crypto import PasswordCipher
from app.db import Base, get_session
from app.main import create_app
from app.models import Store, StoreDevice

# Ключ только для тестов — настоящий живёт в env.
TEST_FERNET_KEY = "Zh6QeCXQKm0MEGaTFdRQ0F7Y1PjXbfIYqEqMBH3o0iE="
TEST_LINE1_LOGIN = "1linya"
TEST_LINE1_PASSWORD = "общий-пароль-первой-линии"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        fernet_key=TEST_FERNET_KEY,
        line1_login=TEST_LINE1_LOGIN,
        line1_password=TEST_LINE1_PASSWORD,
        balance_low_threshold=500.0,
        balance_ussd_wait_seconds=0,
        balance_ussd_retries=2,
        balance_ussd_retry_backoff=1,
        ping_timeout_seconds=0.1,
    )


@pytest.fixture
def cipher() -> PasswordCipher:
    return PasswordCipher(TEST_FERNET_KEY)


@pytest_asyncio.fixture
async def engine():
    """In-memory SQLite: единое соединение (StaticPool), схема из моделей."""
    import app.models  # noqa: F401 — импорт регистрирует таблицы в Base.metadata

    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


@pytest_asyncio.fixture
async def db_session(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def app(session_factory, settings):
    """Приложение с тестовой БД и тестовым конфигом."""
    application = create_app()

    async def _get_session() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    application.dependency_overrides[get_session] = _get_session
    application.dependency_overrides[get_config] = lambda: settings
    return application


@pytest_asyncio.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        # Мутирующие ручки требуют этот заголовок (защита от CSRF).
        headers={"X-Requested-With": "XMLHttpRequest"},
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def store(db_session, cipher) -> Store:
    item = Store(
        code="M16",
        name="Olma M16",
        region="Toshkent",
        gateway_ip="10.1.0.1",
        mikrotik_dns="mikrot.m16.xrnet.dc",
        anydesk_id="123456789",
        login_mikrotik="admin",
        password_encrypted=cipher.encrypt("секретный-пароль-магазина"),
        isp="Uztelecom",
        login_internet="b00005704406",
        sim_number="77 0760118",
        lte_interface="lte1",
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)
    return item


@pytest_asyncio.fixture
async def store_with_devices(db_session, store) -> Store:
    db_session.add_all(
        [
            StoreDevice(
                store_id=store.id,
                kind="mikrotik",
                dns_name="mikrot.m16.xrnet.dc",
                ip_address="10.1.0.1",
                is_ping_target=True,
            ),
            StoreDevice(
                store_id=store.id,
                kind="cash1",
                dns_name="cash1.m16.xrnet.dc",
                ip_address="10.1.0.4",
                is_ping_target=True,
            ),
            StoreDevice(
                store_id=store.id,
                kind="cash2",
                dns_name="cash2.m16.xrnet.dc",
                ip_address="10.1.0.5",
                is_ping_target=True,
            ),
            StoreDevice(
                store_id=store.id,
                kind="cctv",
                dns_name="cctv.m16.xrnet.dc",
                ip_address="10.1.1.10",
                is_ping_target=False,
            ),
        ]
    )
    await db_session.commit()
    return store


@pytest_asyncio.fixture
async def login_as(client, db_session):
    """Залогинить клиента под пользователем с нужной ролью."""
    from app.auth.users import create_user

    async def _login(role: str, username: str | None = None):
        username = username or f"{role}_user"
        user = await create_user(db_session, username, "pass1234", role=role)
        resp = await client.post(
            "/api/auth/login", json={"username": username, "password": "pass1234"}
        )
        assert resp.status_code == 200, resp.text
        return user

    return _login
