"""Управление пользователями (только admin) + журнал «кто кого создал»."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import ROLE_ADMIN, client_ip, csrf_guard
from app.auth.security import hash_password, require_role
from app.auth.users import create_user
from app.db import get_session
from app.models import USER_ROLES, User
from app.services import audit

router = APIRouter(prefix="/users", tags=["users"])


class CreateUserBody(BaseModel):
    username: str
    password: str
    role: str = "line1"
    full_name: str | None = None
    email: str | None = None


class UpdateUserBody(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    full_name: str | None = None


class ResetPasswordBody(BaseModel):
    password: str


def _user_row(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "email": u.email,
        "role": u.role,
        "is_active": u.is_active,
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
        # Кого показываем в разделе «кем создан» — в legacy-сайте этого не было вовсе,
        # поэтому у импортированных пользователей здесь пусто.
        "created_by": u.created_by.username if u.created_by else None,
        "created_by_id": u.created_by_id,
    }


@router.get("")
async def list_users(
    user: User = Depends(require_role(ROLE_ADMIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        (
            await session.execute(
                select(User).options(selectinload(User.created_by)).order_by(User.username)
            )
        )
        .scalars()
        .all()
    )
    return {"users": [_user_row(u) for u in rows], "roles": list(USER_ROLES)}


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(csrf_guard)])
async def add_user(
    body: CreateUserBody,
    request: Request,
    user: User = Depends(require_role(ROLE_ADMIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Создать пользователя.

    Legacy-сайт не проверял ни роль (можно было завести юзера с ролью-опечаткой,
    который потом молча не проходил ни одну проверку), ни дубль логина (UNIQUE
    выстреливал 500-й). Проверяем оба случая.
    """
    if body.role not in USER_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Недопустимая роль: {body.role}")
    if len(body.password) < 4:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Пароль короче 4 символов")
    try:
        created = await create_user(
            session,
            body.username,
            body.password,
            role=body.role,
            full_name=body.full_name,
            email=body.email,
            created_by_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_USER_CREATE,
        object_type="user",
        object_id=created.id,
        object_label=created.username,
        details={"role": created.role},
        ip=client_ip(request),
    )
    return {"user": _user_row(created)}


@router.patch("/{user_id}", dependencies=[Depends(csrf_guard)])
async def update_user(
    user_id: int,
    body: UpdateUserBody,
    request: Request,
    user: User = Depends(require_role(ROLE_ADMIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")
    data = body.model_dump(exclude_unset=True)
    if "role" in data and data["role"] not in USER_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Недопустимая роль")
    # Как в legacy: себя заблокировать нельзя, иначе админ запрёт сам себя.
    if data.get("is_active") is False and target.id == user.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нельзя заблокировать себя")

    before = {k: getattr(target, k) for k in data}
    for field, value in data.items():
        setattr(target, field, value)
    await session.commit()
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_USER_UPDATE,
        object_type="user",
        object_id=target.id,
        object_label=target.username,
        details=audit.diff_fields(before, data) or None,
        ip=client_ip(request),
    )
    return {"user": _user_row(target)}


@router.post("/{user_id}/reset-password", dependencies=[Depends(csrf_guard)])
async def reset_password(
    user_id: int,
    body: ResetPasswordBody,
    request: Request,
    user: User = Depends(require_role(ROLE_ADMIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")
    if len(body.password) < 4:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Пароль короче 4 символов")
    target.password_hash = hash_password(body.password)
    await session.commit()
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_USER_RESET_PASSWORD,
        object_type="user",
        object_id=target.id,
        object_label=target.username,
        ip=client_ip(request),
    )
    return {"ok": True}
