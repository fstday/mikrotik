"""Пользователи: создание с автором, роли, аутентификация, rehash legacy-хэшей."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.auth.security import hash_password
from app.auth.users import authenticate, create_user, set_user_role
from app.config import Settings
from app.models import User
from tests.test_auth_security import make_werkzeug_scrypt_hash


class TestCreateUser:
    async def test_creates_with_hashed_password(self, db_session):
        user = await create_user(db_session, "ivan", "pass123", role="engineer")
        assert user.id is not None
        assert user.password_hash != "pass123"
        assert user.role == "engineer"

    async def test_records_creator(self, db_session):
        admin = await create_user(db_session, "admin1", "x", role="admin")
        created = await create_user(
            db_session, "ivan", "x", role="engineer", created_by_id=admin.id
        )
        assert created.created_by_id == admin.id

    async def test_creator_optional_for_bootstrap(self, db_session):
        user = await create_user(db_session, "first", "x", role="admin")
        assert user.created_by_id is None

    async def test_rejects_unknown_role(self, db_session):
        with pytest.raises(ValueError, match="роль"):
            await create_user(db_session, "ivan", "x", role="superadmin")

    async def test_rejects_duplicate_username(self, db_session):
        await create_user(db_session, "ivan", "x", role="engineer")
        with pytest.raises(ValueError, match="занят"):
            await create_user(db_session, "ivan", "y", role="admin")

    async def test_default_role_is_line1(self, db_session):
        user = await create_user(db_session, "ivan", "x")
        assert user.role == "line1"


class TestSetRole:
    async def test_changes_role(self, db_session):
        user = await create_user(db_session, "ivan", "x", role="line1")
        await set_user_role(db_session, user.id, "engineer")
        assert user.role == "engineer"

    async def test_rejects_unknown_role(self, db_session):
        user = await create_user(db_session, "ivan", "x")
        with pytest.raises(ValueError, match="роль"):
            await set_user_role(db_session, user.id, "root")


class TestAuthenticate:
    async def test_success(self, db_session):
        await create_user(db_session, "ivan", "pass123", role="engineer")
        user = await authenticate(db_session, "ivan", "pass123")
        assert user is not None
        assert user.last_login_at is not None

    async def test_wrong_password(self, db_session):
        await create_user(db_session, "ivan", "pass123")
        assert await authenticate(db_session, "ivan", "nope") is None

    async def test_unknown_user(self, db_session):
        assert await authenticate(db_session, "ghost", "x") is None

    async def test_inactive_user_rejected(self, db_session):
        user = await create_user(db_session, "ivan", "pass123")
        user.is_active = False
        await db_session.commit()
        assert await authenticate(db_session, "ivan", "pass123") is None


class TestRehashOnLogin:
    """Legacy-юзеры приезжают со scrypt; после первого входа хэш становится bcrypt."""

    async def test_legacy_user_can_log_in(self, db_session):
        db_session.add(
            User(
                username="admin1",
                password_hash=make_werkzeug_scrypt_hash("СМЕНИТЬ_ПАРОЛЬ"),
                role="admin",
            )
        )
        await db_session.commit()
        assert await authenticate(db_session, "admin1", "СМЕНИТЬ_ПАРОЛЬ") is not None

    async def test_hash_upgraded_to_bcrypt_after_login(self, db_session):
        db_session.add(
            User(
                username="admin1",
                password_hash=make_werkzeug_scrypt_hash("СМЕНИТЬ_ПАРОЛЬ"),
                role="admin",
            )
        )
        await db_session.commit()

        await authenticate(db_session, "admin1", "СМЕНИТЬ_ПАРОЛЬ")

        user = (
            await db_session.execute(select(User).where(User.username == "admin1"))
        ).scalar_one()
        assert not user.password_hash.startswith("scrypt:")
        # и после апгрейда пароль по-прежнему подходит
        assert await authenticate(db_session, "admin1", "СМЕНИТЬ_ПАРОЛЬ") is not None

    async def test_bcrypt_hash_left_alone(self, db_session):
        await create_user(db_session, "ivan", "pass123")
        before = (
            await db_session.execute(select(User).where(User.username == "ivan"))
        ).scalar_one().password_hash

        await authenticate(db_session, "ivan", "pass123")

        after = (
            await db_session.execute(select(User).where(User.username == "ivan"))
        ).scalar_one().password_hash
        assert after == before

    async def test_failed_login_does_not_rehash(self, db_session):
        legacy = make_werkzeug_scrypt_hash("правильный")
        db_session.add(User(username="admin1", password_hash=legacy, role="admin"))
        await db_session.commit()

        await authenticate(db_session, "admin1", "неправильный")

        user = (
            await db_session.execute(select(User).where(User.username == "admin1"))
        ).scalar_one()
        assert user.password_hash == legacy


class TestBootstrapAdmin:
    async def test_creates_admin_when_none(self, db_session):
        from app.auth.users import ensure_bootstrap_admin

        settings = Settings(bootstrap_admin_username="root", bootstrap_admin_password="x")
        await ensure_bootstrap_admin(db_session, settings)
        user = (
            await db_session.execute(select(User).where(User.username == "root"))
        ).scalar_one()
        assert user.role == "admin"

    async def test_noop_when_admin_exists(self, db_session):
        from app.auth.users import ensure_bootstrap_admin

        await create_user(db_session, "admin1", "x", role="admin")
        settings = Settings(bootstrap_admin_username="root", bootstrap_admin_password="x")
        await ensure_bootstrap_admin(db_session, settings)
        assert (
            await db_session.execute(select(User).where(User.username == "root"))
        ).first() is None
