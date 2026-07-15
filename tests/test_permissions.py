"""Матрица роль × ручка.

Утверждение «роли воспроизведены из legacy-сайта точно» может доказать только матрица.
Правила оттуда:
  admin    — всё, включая управление пользователями;
  engineer — магазины (создание/правка/удаление), но НЕ пользователи;
  line1    — смотрит всё, правит 4 поля, пользователей и создание/удаление не трогает.
Иерархии нет: admin не является неявно engineer, каждая ручка перечисляет роли явно.
"""
from __future__ import annotations

import pytest

ROLES = ("admin", "engineer", "line1")

# (метод, путь, тело) → {роль: ожидаемый «не-403» доступ}
MATRIX = [
    # Смотреть реестр может любой залогиненный.
    ("GET", "/api/stores", None, {"admin": True, "engineer": True, "line1": True}),
    ("GET", "/api/alerts", None, {"admin": True, "engineer": True, "line1": True}),
    ("GET", "/api/statuses", None, {"admin": True, "engineer": True, "line1": True}),
    (
        "GET",
        "/api/statuses/offline-cash",
        None,
        {"admin": True, "engineer": True, "line1": True},
    ),
    ("GET", "/api/analytics/fleet", None, {"admin": True, "engineer": True, "line1": True}),
    # Создание/удаление магазина — только admin и engineer.
    (
        "POST",
        "/api/stores",
        {"code": "NEW1", "region": "Toshkent"},
        {"admin": True, "engineer": True, "line1": False},
    ),
    # Проверка баланса — действие, не просмотр.
    (
        "POST",
        "/api/balance/check",
        {"all": True},
        {"admin": True, "engineer": True, "line1": False},
    ),
    # Пользователи и аудит — только admin.
    ("GET", "/api/users", None, {"admin": True, "engineer": False, "line1": False}),
    (
        "POST",
        "/api/users",
        {"username": "new_one", "password": "pass1234", "role": "line1"},
        {"admin": True, "engineer": False, "line1": False},
    ),
    ("GET", "/api/audit", None, {"admin": True, "engineer": False, "line1": False}),
]


async def _call(client, method: str, path: str, body):
    if method == "GET":
        return await client.get(path)
    return await client.post(path, json=body or {})


@pytest.mark.parametrize("method,path,body,expected", MATRIX)
@pytest.mark.parametrize("role", ROLES)
async def test_role_matrix(client, login_as, store, role, method, path, body, expected):
    await login_as(role)
    resp = await _call(client, method, path, body)
    allowed = expected[role]
    if allowed:
        assert resp.status_code != 403, f"{role} должен иметь доступ к {method} {path}"
    else:
        assert resp.status_code == 403, f"{role} НЕ должен иметь доступ к {method} {path}"


class TestAnonymous:
    """Без входа не пускаем никуда, кроме логина и healthz."""

    @pytest.mark.parametrize(
        "path", ["/api/stores", "/api/users", "/api/audit", "/api/statuses", "/api/alerts"]
    )
    async def test_anonymous_rejected(self, client, path):
        assert (await client.get(path)).status_code == 401

    async def test_healthz_open(self, client):
        assert (await client.get("/healthz")).status_code == 200

    async def test_me_requires_login(self, client):
        assert (await client.get("/api/auth/me")).status_code == 401


class TestNoRoleHierarchy:
    """В legacy-сайте иерархии не было — admin не «наследует» права инженера неявно.

    Ручки магазинов admin проходит потому, что он ЯВНО перечислен, а не потому,
    что «главнее». Проверяем, что суперроли-байпаса не осталось.
    """

    async def test_admin_allowed_explicitly_not_by_bypass(self, client, login_as, store):
        from app.auth.security import require_role
        from fastapi import HTTPException

        dependency = require_role("engineer")  # admin здесь НЕ перечислен

        class FakeAdmin:
            role = "admin"
            is_active = True

        with pytest.raises(HTTPException) as exc:
            await dependency(user=FakeAdmin())
        assert exc.value.status_code == 403


class TestInactiveUser:
    async def test_blocked_user_loses_access(self, client, login_as, db_session):
        user = await login_as("admin")
        assert (await client.get("/api/stores")).status_code == 200

        user.is_active = False
        await db_session.commit()

        # Сессия ещё в куке, но доступ обязан пропасть немедленно.
        assert (await client.get("/api/stores")).status_code == 401


class TestCsrf:
    """Мутирующие ручки требуют заголовок X-Requested-With (в legacy CSRF не было)."""

    async def test_post_without_header_rejected(self, app, login_as, client):
        from httpx import ASGITransport, AsyncClient

        await login_as("admin")
        cookies = client.cookies
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", cookies=cookies
        ) as bare:
            resp = await bare.post("/api/stores", json={"code": "X1", "region": "R"})
        assert resp.status_code == 403

    async def test_get_without_header_allowed(self, app, login_as, client):
        from httpx import ASGITransport, AsyncClient

        await login_as("admin")
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", cookies=client.cookies
        ) as bare:
            resp = await bare.get("/api/stores")
        assert resp.status_code == 200
