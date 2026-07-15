"""Реестр магазинов: CRUD, правила line1, раскрытие пароля, аудит."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import AuditLog, Store
from tests.conftest import TEST_LINE1_LOGIN, TEST_LINE1_PASSWORD


class TestListStores:
    async def test_returns_stores_with_filters_data(self, client, login_as, store):
        await login_as("admin")
        data = (await client.get("/api/stores")).json()
        assert len(data["stores"]) == 1
        assert data["stores"][0]["code"] == "M16"
        assert data["regions"] == ["Toshkent"]
        assert data["isps"] == ["Uztelecom"]

    async def test_password_never_in_listing(self, client, login_as, store):
        await login_as("admin")
        body = (await client.get("/api/stores")).text
        assert "секретный-пароль-магазина" not in body
        assert "password_encrypted" not in body

    async def test_line1_sees_shared_login_not_real(self, client, login_as, store):
        """line1 не должна видеть настоящий логин роутера ни на одной поверхности."""
        await login_as("line1")
        data = (await client.get("/api/stores")).json()
        assert data["stores"][0]["login_mikrotik"] == TEST_LINE1_LOGIN

    async def test_engineer_sees_real_login(self, client, login_as, store):
        await login_as("engineer")
        data = (await client.get("/api/stores")).json()
        assert data["stores"][0]["login_mikrotik"] == "admin"


class TestGetStore:
    async def test_includes_devices(self, client, login_as, store_with_devices):
        await login_as("admin")
        data = (await client.get(f"/api/stores/{store_with_devices.id}")).json()
        assert {d["kind"] for d in data["devices"]} == {
            "mikrotik",
            "cash1",
            "cash2",
            "cctv",
        }

    async def test_404_for_unknown(self, client, login_as):
        await login_as("admin")
        assert (await client.get("/api/stores/999")).status_code == 404


class TestCreateStore:
    async def test_creates_and_uppercases_code(self, client, login_as, db_session):
        await login_as("engineer")
        resp = await client.post(
            "/api/stores", json={"code": "dz1", "region": "Jizzax", "password": "pw"}
        )
        assert resp.status_code == 201
        assert resp.json()["store"]["code"] == "DZ1"

    async def test_name_defaults_to_code(self, client, login_as):
        await login_as("engineer")
        resp = await client.post("/api/stores", json={"code": "N1", "region": "R"})
        assert resp.json()["store"]["name"] == "N1"

    async def test_duplicate_code_conflicts(self, client, login_as, store):
        await login_as("engineer")
        resp = await client.post("/api/stores", json={"code": "M16", "region": "R"})
        assert resp.status_code == 409

    async def test_duplicate_is_case_insensitive(self, client, login_as, store):
        await login_as("engineer")
        resp = await client.post("/api/stores", json={"code": "m16", "region": "R"})
        assert resp.status_code == 409

    async def test_empty_code_rejected(self, client, login_as):
        await login_as("engineer")
        resp = await client.post("/api/stores", json={"code": "  ", "region": "R"})
        assert resp.status_code == 400

    async def test_password_stored_encrypted(self, client, login_as, db_session, cipher):
        await login_as("engineer")
        await client.post(
            "/api/stores", json={"code": "P1", "region": "R", "password": "тайна"}
        )
        created = (
            await db_session.execute(select(Store).where(Store.code == "P1"))
        ).scalar_one()
        assert created.password_encrypted != b"\xd1\x82"
        assert cipher.decrypt(created.password_encrypted) == "тайна"

    async def test_writes_audit(self, client, login_as, db_session):
        await login_as("engineer")
        await client.post("/api/stores", json={"code": "A1", "region": "R"})
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "store.create")
            )
        ).scalar_one()
        assert entry.object_label == "A1"
        assert entry.actor_username == "engineer_user"


class TestLine1EditRestriction:
    """Главное правило line1: серверно разрешены ровно 4 поля."""

    async def test_line1_can_edit_allowed_fields(self, client, login_as, store, db_session):
        await login_as("line1")
        resp = await client.patch(
            f"/api/stores/{store.id}",
            json={"anydesk_id": "999", "isp": "Comnet", "sim_number": "77 000",
                  "login_internet": "new_login"},
        )
        assert resp.status_code == 200
        await db_session.refresh(store)
        assert store.anydesk_id == "999"
        assert store.isp == "Comnet"

    async def test_line1_cannot_change_forbidden_fields(
        self, client, login_as, store, db_session
    ):
        """Попытка протащить лишние поля молча игнорируется, а не применяется."""
        await login_as("line1")
        resp = await client.patch(
            f"/api/stores/{store.id}",
            json={
                "anydesk_id": "999",
                "gateway_ip": "6.6.6.6",
                "login_mikrotik": "hacker",
                "region": "Взлом",
                "is_active": False,
            },
        )
        assert resp.status_code == 200
        await db_session.refresh(store)
        assert store.anydesk_id == "999"  # разрешённое применилось
        assert store.gateway_ip == "10.1.0.1"  # запрещённые — нет
        assert store.login_mikrotik == "admin"
        assert store.region == "Toshkent"
        assert store.is_active is True

    async def test_line1_cannot_change_store_password(
        self, client, login_as, store, db_session, cipher
    ):
        await login_as("line1")
        await client.patch(f"/api/stores/{store.id}", json={"password": "подмена"})
        await db_session.refresh(store)
        assert cipher.decrypt(store.password_encrypted) == "секретный-пароль-магазина"

    async def test_engineer_can_change_forbidden_for_line1_fields(
        self, client, login_as, store, db_session
    ):
        await login_as("engineer")
        await client.patch(f"/api/stores/{store.id}", json={"gateway_ip": "10.9.9.1"})
        await db_session.refresh(store)
        assert store.gateway_ip == "10.9.9.1"


class TestUpdateStore:
    async def test_empty_password_keeps_existing(
        self, client, login_as, store, db_session, cipher
    ):
        """Пустой пароль означает «не менять» — как в legacy-форме."""
        await login_as("admin")
        await client.patch(f"/api/stores/{store.id}", json={"password": ""})
        await db_session.refresh(store)
        assert cipher.decrypt(store.password_encrypted) == "секретный-пароль-магазина"

    async def test_password_change_audited_without_value(
        self, client, login_as, store, db_session
    ):
        await login_as("admin")
        await client.patch(f"/api/stores/{store.id}", json={"password": "новый-пароль"})
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "store.update")
            )
        ).scalar_one()
        assert "новый-пароль" not in str(entry.details)
        assert entry.details["password"] == ["***", "***"]

    async def test_updated_by_recorded(self, client, login_as, store, db_session):
        await login_as("engineer")
        await client.patch(f"/api/stores/{store.id}", json={"isp": "Sarkor"})
        await db_session.refresh(store)
        assert store.updated_by == "engineer_user"

    async def test_404_for_unknown(self, client, login_as):
        await login_as("admin")
        assert (await client.patch("/api/stores/999", json={})).status_code == 404


class TestDeleteStore:
    async def test_admin_can_delete(self, client, login_as, store, db_session):
        await login_as("admin")
        assert (await client.delete(f"/api/stores/{store.id}")).status_code == 200
        assert (await db_session.execute(select(Store))).first() is None

    async def test_delete_audited(self, client, login_as, store, db_session):
        await login_as("admin")
        await client.delete(f"/api/stores/{store.id}")
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "store.delete")
            )
        ).scalar_one()
        assert entry.object_label == "M16"

    async def test_404_for_unknown(self, client, login_as):
        await login_as("admin")
        assert (await client.delete("/api/stores/999")).status_code == 404


class TestRevealPassword:
    async def test_engineer_gets_real_password(self, client, login_as, store):
        await login_as("engineer")
        data = (await client.post(f"/api/stores/{store.id}/reveal-password")).json()
        assert data["password"] == "секретный-пароль-магазина"
        assert data["login"] == "admin"

    async def test_line1_gets_shared_password_never_real(self, client, login_as, store):
        """Ключевое правило legacy: line1 не получает настоящий пароль ниоткуда."""
        await login_as("line1")
        data = (await client.post(f"/api/stores/{store.id}/reveal-password")).json()
        assert data["password"] == TEST_LINE1_PASSWORD
        assert data["login"] == TEST_LINE1_LOGIN
        assert data["password"] != "секретный-пароль-магазина"

    async def test_reveal_is_audited(self, client, login_as, store, db_session):
        """В legacy это был GET без роли и без следов — теперь каждый показ в журнале."""
        await login_as("engineer")
        await client.post(f"/api/stores/{store.id}/reveal-password")
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "store.password_reveal")
            )
        ).scalar_one()
        assert entry.object_label == "M16"
        assert entry.details == {"shared": False}
        assert "секретный" not in str(entry.details)

    async def test_line1_reveal_marked_shared_in_audit(
        self, client, login_as, store, db_session
    ):
        await login_as("line1")
        await client.post(f"/api/stores/{store.id}/reveal-password")
        entry = (
            await db_session.execute(
                select(AuditLog).where(AuditLog.action == "store.password_reveal")
            )
        ).scalar_one()
        assert entry.details == {"shared": True}

    async def test_get_method_not_allowed(self, client, login_as, store):
        """Раскрытие пароля не должно быть GET-ом: его дёрнет <img> и запишет прокси."""
        await login_as("admin")
        resp = await client.get(f"/api/stores/{store.id}/reveal-password")
        assert resp.status_code == 405

    async def test_404_for_unknown(self, client, login_as):
        await login_as("admin")
        assert (await client.post("/api/stores/999/reveal-password")).status_code == 404
