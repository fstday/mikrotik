"""Управление пользователями и раздел «кто кого создал»."""
from __future__ import annotations

from sqlalchemy import select

from app.models import AuditLog, User


class TestListUsers:
    async def test_lists_with_roles(self, client, login_as):
        await login_as("admin")
        data = (await client.get("/api/users")).json()
        assert data["roles"] == ["admin", "engineer", "line1"]
        assert len(data["users"]) == 1

    async def test_password_hash_not_exposed(self, client, login_as):
        await login_as("admin")
        assert "password_hash" not in (await client.get("/api/users")).text


class TestCreateUser:
    async def test_creates(self, client, login_as):
        await login_as("admin")
        resp = await client.post(
            "/api/users",
            json={"username": "ivan", "password": "pass1234", "role": "engineer",
                  "full_name": "Иван Петров"},
        )
        assert resp.status_code == 201
        assert resp.json()["user"]["full_name"] == "Иван Петров"

    async def test_records_who_created(self, client, login_as):
        """Раздел «кто какого пользователя создал» — в legacy этого не было вовсе."""
        creator = await login_as("admin", username="boss")
        resp = await client.post(
            "/api/users", json={"username": "ivan", "password": "pass1234", "role": "line1"}
        )
        assert resp.json()["user"]["created_by"] == "boss"
        assert resp.json()["user"]["created_by_id"] == creator.id

    async def test_creator_visible_in_listing(self, client, login_as):
        await login_as("admin", username="boss")
        await client.post(
            "/api/users", json={"username": "ivan", "password": "pass1234", "role": "line1"}
        )
        users = {u["username"]: u for u in (await client.get("/api/users")).json()["users"]}
        assert users["ivan"]["created_by"] == "boss"
        assert users["boss"]["created_by"] is None  # сам создан не человеком

    async def test_rejects_unknown_role(self, client, login_as):
        """Legacy брал роль из формы как есть — можно было завести мёртвого юзера."""
        await login_as("admin")
        resp = await client.post(
            "/api/users",
            json={"username": "ivan", "password": "pass1234", "role": "superadmin"},
        )
        assert resp.status_code == 400

    async def test_rejects_duplicate_username(self, client, login_as):
        """В legacy дубль ловил UNIQUE и отдавал 500."""
        await login_as("admin")
        body = {"username": "ivan", "password": "pass1234", "role": "line1"}
        assert (await client.post("/api/users", json=body)).status_code == 201
        assert (await client.post("/api/users", json=body)).status_code == 409

    async def test_rejects_short_password(self, client, login_as):
        await login_as("admin")
        resp = await client.post(
            "/api/users", json={"username": "ivan", "password": "abc", "role": "line1"}
        )
        assert resp.status_code == 400

    async def test_creation_audited(self, client, login_as, db_session):
        await login_as("admin")
        await client.post(
            "/api/users", json={"username": "ivan", "password": "pass1234", "role": "line1"}
        )
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "user.create")
            )
        ).scalar_one()
        assert entry.object_label == "ivan"
        assert entry.details == {"role": "line1"}


class TestUpdateUser:
    async def test_change_role(self, client, login_as, db_session):
        await login_as("admin")
        created = (
            await client.post(
                "/api/users",
                json={"username": "ivan", "password": "pass1234", "role": "line1"},
            )
        ).json()["user"]
        resp = await client.patch(f"/api/users/{created['id']}", json={"role": "engineer"})
        assert resp.json()["user"]["role"] == "engineer"

    async def test_block_user(self, client, login_as):
        await login_as("admin")
        created = (
            await client.post(
                "/api/users",
                json={"username": "ivan", "password": "pass1234", "role": "line1"},
            )
        ).json()["user"]
        resp = await client.patch(f"/api/users/{created['id']}", json={"is_active": False})
        assert resp.json()["user"]["is_active"] is False

    async def test_cannot_block_self(self, client, login_as):
        """Как в legacy: кнопка блокировки на своей строке не показывалась."""
        me = await login_as("admin")
        resp = await client.patch(f"/api/users/{me.id}", json={"is_active": False})
        assert resp.status_code == 400

    async def test_rejects_unknown_role(self, client, login_as):
        me = await login_as("admin")
        assert (
            await client.patch(f"/api/users/{me.id}", json={"role": "root"})
        ).status_code == 400

    async def test_404_unknown_user(self, client, login_as):
        await login_as("admin")
        assert (await client.patch("/api/users/999", json={})).status_code == 404


class TestResetPassword:
    async def test_admin_resets(self, client, login_as, db_session):
        await login_as("admin")
        created = (
            await client.post(
                "/api/users",
                json={"username": "ivan", "password": "pass1234", "role": "line1"},
            )
        ).json()["user"]
        resp = await client.post(
            f"/api/users/{created['id']}/reset-password", json={"password": "новый1234"}
        )
        assert resp.status_code == 200

        from app.auth.users import authenticate

        assert await authenticate(db_session, "ivan", "новый1234") is not None

    async def test_short_password_rejected(self, client, login_as):
        me = await login_as("admin")
        resp = await client.post(
            f"/api/users/{me.id}/reset-password", json={"password": "ab"}
        )
        assert resp.status_code == 400

    async def test_reset_audited(self, client, login_as, db_session):
        me = await login_as("admin")
        await client.post(
            f"/api/users/{me.id}/reset-password", json={"password": "новый1234"}
        )
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "user.reset_password")
            )
        ).scalar_one()
        assert entry.object_label == "admin_user"

    async def test_404_unknown(self, client, login_as):
        await login_as("admin")
        assert (
            await client.post("/api/users/999/reset-password", json={"password": "xxxx"})
        ).status_code == 404


class TestChangeOwnPassword:
    async def test_changes_with_correct_current(self, client, login_as, db_session):
        await login_as("line1")
        resp = await client.post(
            "/api/auth/change-password",
            json={"current_password": "pass1234", "new_password": "другой1234"},
        )
        assert resp.status_code == 200

        from app.auth.users import authenticate

        assert await authenticate(db_session, "line1_user", "другой1234") is not None

    async def test_wrong_current_rejected(self, client, login_as):
        await login_as("line1")
        resp = await client.post(
            "/api/auth/change-password",
            json={"current_password": "неверный", "new_password": "другой1234"},
        )
        assert resp.status_code == 400

    async def test_short_new_rejected(self, client, login_as):
        await login_as("line1")
        resp = await client.post(
            "/api/auth/change-password",
            json={"current_password": "pass1234", "new_password": "ab"},
        )
        assert resp.status_code == 400


class TestAuditEndpoint:
    async def test_lists_entries(self, client, login_as):
        await login_as("admin")
        data = (await client.get("/api/audit")).json()
        # Сам вход уже попал в журнал.
        assert any(e["action"] == "login" for e in data["entries"])

    async def test_filter_by_action(self, client, login_as, store):
        await login_as("admin")
        await client.post(f"/api/stores/{store.id}/reveal-password")
        data = (await client.get("/api/audit?action=store.password_reveal")).json()
        assert len(data["entries"]) == 1
        assert data["entries"][0]["object_label"] == "M16"

    async def test_filter_by_actor(self, client, login_as):
        await login_as("admin", username="boss")
        data = (await client.get("/api/audit?actor=boss")).json()
        assert all(e["actor"] == "boss" for e in data["entries"])

    async def test_login_recorded(self, client, login_as, db_session):
        await login_as("engineer")
        entry = (
            await db_session.execute(select(AuditLog).where(AuditLog.action == "login"))
        ).scalar_one()
        assert entry.actor_username == "engineer_user"
