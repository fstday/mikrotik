"""JSON API + RBAC (TDD) — то, что потребляет Vue-фронтенд."""
import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.users import create_user
from app.models import Alert, BalanceSnapshot, Store, now_utc


@pytest.fixture
async def seeded(app, session_factory):
    async with session_factory() as s:
        await create_user(s, "super", "pw", role="superadmin")
        await create_user(s, "oper", "pw", role="operator")
        await create_user(s, "view", "pw", role="viewer")
        store = Store(mikrotik_id="OLMA-001", name="Olma Chilanzar",
                      mikrotik_host="10.6.10.1", is_active=True)
        s.add(store)
        await s.commit()
        await s.refresh(store)
        s.add(BalanceSnapshot(store_id=store.id, balance=42.0, unit="MB",
                              status="ok", checked_at=now_utc()))
        s.add(Alert(store_id=store.id, severity="zero", message="нулевой баланс"))
        await s.commit()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


async def _login(client, username, password="pw"):
    return await client.post("/api/auth/login", json={"username": username, "password": password})


# --- Auth ---------------------------------------------------------------------

async def test_login_success_and_me(seeded):
    r = await _login(seeded, "view")
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "viewer"
    me = await seeded.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "view"


async def test_login_failure(seeded):
    assert (await _login(seeded, "view", "bad")).status_code == 401


async def test_me_unauthenticated_401(seeded):
    assert (await seeded.get("/api/auth/me")).status_code == 401


async def test_logout(seeded):
    await _login(seeded, "view")
    assert (await seeded.post("/api/auth/logout")).status_code == 200
    assert (await seeded.get("/api/auth/me")).status_code == 401


# --- Stores / history ---------------------------------------------------------

async def test_stores_requires_auth(seeded):
    assert (await seeded.get("/api/stores")).status_code == 401


async def test_stores_list(seeded):
    await _login(seeded, "view")
    r = await seeded.get("/api/stores")
    assert r.status_code == 200
    stores = r.json()["stores"]
    assert stores[0]["name"] == "Olma Chilanzar"
    assert stores[0]["status"] == "ok"
    assert stores[0]["balance"] == 42.0


async def test_store_history(seeded):
    await _login(seeded, "view")
    r = await seeded.get("/api/stores/1/history")
    assert r.status_code == 200
    body = r.json()
    assert body["store"]["name"] == "Olma Chilanzar"
    assert len(body["snapshots"]) == 1
    assert (await seeded.get("/api/stores/9999/history")).status_code == 404


# --- Refresh / alerts RBAC ----------------------------------------------------

async def test_refresh_forbidden_for_viewer(seeded):
    await _login(seeded, "view")
    assert (await seeded.post("/api/refresh")).status_code == 403


async def test_alerts_and_ack_rbac(seeded):
    await _login(seeded, "view")
    r = await seeded.get("/api/alerts")
    assert r.status_code == 200
    assert r.json()["alerts"][0]["store_name"] == "Olma Chilanzar"
    # viewer не может квитировать
    assert (await seeded.post("/api/alerts/1/ack")).status_code == 403
    await seeded.post("/api/auth/logout")
    # operator может
    await _login(seeded, "oper")
    assert (await seeded.post("/api/alerts/1/ack")).status_code == 200


# --- Users (superadmin) -------------------------------------------------------

async def test_users_superadmin_only(seeded):
    await _login(seeded, "oper")
    assert (await seeded.get("/api/users")).status_code == 403
    await seeded.post("/api/auth/logout")
    await _login(seeded, "super")
    r = await seeded.get("/api/users")
    assert r.status_code == 200
    assert any(u["username"] == "super" for u in r.json()["users"])


async def test_create_user_and_change_role(seeded):
    await _login(seeded, "super")
    created = await seeded.post(
        "/api/users",
        json={"username": "newop", "password": "pw", "role": "operator", "email": ""},
    )
    assert created.status_code == 200
    uid = created.json()["user"]["id"]
    changed = await seeded.post(f"/api/users/{uid}/role", json={"role": "viewer"})
    assert changed.status_code == 200
    assert changed.json()["user"]["role"] == "viewer"


async def test_spa_index_served(seeded):
    # корень отдаёт SPA (index.html)
    r = await seeded.get("/")
    assert r.status_code == 200
    assert "olma-logo" in r.text.lower() or "id=\"app\"" in r.text
