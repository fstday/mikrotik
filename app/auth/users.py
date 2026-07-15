"""Операции с пользователями: создание, аутентификация, роли, bootstrap-админ."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password, verify_password
from app.config import Settings
from app.models import USER_ROLES, User, now_utc


async def create_user(
    session: AsyncSession,
    username: str,
    password: str,
    *,
    role: str = "viewer",
    email: str | None = None,
) -> User:
    if role not in USER_ROLES:
        raise ValueError(f"Недопустимая роль: {role}")
    user = User(
        username=username,
        email=email,
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def set_user_role(session: AsyncSession, user_id: int, role: str) -> User:
    if role not in USER_ROLES:
        raise ValueError(f"Недопустимая роль: {role}")
    user = await session.get(User, user_id)
    if user is None:
        raise ValueError("Пользователь не найден")
    user.role = role
    await session.commit()
    return user


async def authenticate(
    session: AsyncSession, username: str, password: str
) -> User | None:
    user = (
        await session.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    user.last_login_at = now_utc()
    await session.commit()
    return user


async def ensure_bootstrap_admin(session: AsyncSession, settings: Settings) -> None:
    """Создать первого суперадмина, если суперадминов ещё нет."""
    exists = (
        await session.execute(select(User).where(User.role == "superadmin"))
    ).first()
    if exists:
        return
    await create_user(
        session,
        settings.bootstrap_admin_username,
        settings.bootstrap_admin_password,
        role="superadmin",
        email=settings.bootstrap_admin_email,
    )
