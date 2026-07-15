"""Ручки аутентификации."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_ip, csrf_guard
from app.auth.security import (
    get_current_user,
    hash_password,
    require_user,
    verify_password,
)
from app.auth.users import authenticate
from app.db import get_session
from app.models import User
from app.services import audit

router = APIRouter(prefix="/auth", tags=["auth"])


def user_dict(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "email": u.email,
        "role": u.role,
        "is_active": u.is_active,
    }


class LoginBody(BaseModel):
    username: str
    password: str


class ChangePasswordBody(BaseModel):
    current_password: str
    new_password: str


@router.post("/login", dependencies=[Depends(csrf_guard)])
async def login(
    body: LoginBody,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await authenticate(session, body.username, body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")
    request.session["user_id"] = user.id
    request.session["role"] = user.role
    await audit.record(
        session, actor=user, action=audit.ACTION_LOGIN, ip=client_ip(request)
    )
    return {"user": user_dict(user)}


@router.post("/logout", dependencies=[Depends(csrf_guard)])
async def logout(request: Request) -> dict:
    request.session.clear()
    return {"ok": True}


@router.get("/me")
async def me(user: User | None = Depends(get_current_user)) -> dict:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return {"user": user_dict(user)}


@router.post("/change-password", dependencies=[Depends(csrf_guard)])
async def change_password(
    body: ChangePasswordBody,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Текущий пароль неверен")
    if len(body.new_password) < 4:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Пароль короче 4 символов"
        )
    user.password_hash = hash_password(body.new_password)
    await session.commit()
    return {"ok": True}
