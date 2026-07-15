"""Юнит-тесты авторизации: хеш паролей, пользователи, bootstrap-админ."""
from sqlalchemy import select

from app.auth.security import hash_password, verify_password
from app.auth.users import (
    authenticate,
    create_user,
    ensure_bootstrap_admin,
    set_user_role,
)
from app.models import User


# --- Хеширование --------------------------------------------------------------

def test_hash_and_verify_password():
    h = hash_password("s3cret")
    assert h != "s3cret"
    assert verify_password("s3cret", h) is True
    assert verify_password("wrong", h) is False


def test_hash_handles_long_password():
    h = hash_password("x" * 200)  # bcrypt ограничен 72 байтами — не должно падать
    assert verify_password("x" * 200, h) is True


# --- Пользователи -------------------------------------------------------------

async def test_create_user_and_change_role(db_session):
    user = await create_user(
        db_session, "operator1", "pw", role="operator", email="o@olma.local"
    )
    assert user.id is not None
    assert user.role == "operator"

    await set_user_role(db_session, user.id, "viewer")
    await db_session.refresh(user)
    assert user.role == "viewer"


async def test_authenticate(db_session):
    await create_user(db_session, "boss", "pw", role="superadmin")
    assert (await authenticate(db_session, "boss", "pw")) is not None
    assert (await authenticate(db_session, "boss", "bad")) is None
    assert (await authenticate(db_session, "ghost", "pw")) is None


async def test_ensure_bootstrap_admin_creates_once(db_session):
    from app.config import Settings

    settings = Settings(
        bootstrap_admin_username="root",
        bootstrap_admin_password="rootpw",
        bootstrap_admin_email="r@olma.local",
    )
    await ensure_bootstrap_admin(db_session, settings)
    await ensure_bootstrap_admin(db_session, settings)  # повторно — без дубля

    admins = (
        await db_session.execute(select(User).where(User.role == "superadmin"))
    ).scalars().all()
    assert len(admins) == 1
    assert admins[0].username == "root"
