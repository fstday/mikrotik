"""JSON API для Vue-фронтенда."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import get_current_user, require_role, require_user
from app.auth.users import authenticate, create_user, set_user_role
from app.db import get_session
from app.models import USER_ROLES, Store, User
from app.services.alerts import acknowledge_alert
from app.services.reports import (
    active_alerts,
    consumption_series,
    dashboard_rows,
    store_history,
)
from app.services.runner import run_refresh

router = APIRouter(prefix="/api")

CAN_ACT = ("superadmin", "operator")


def _user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "email": u.email, "role": u.role,
            "is_active": u.is_active}


# --- Auth ---------------------------------------------------------------------

class LoginBody(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
async def login(
    body: LoginBody,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    user = await authenticate(session, body.username, body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")
    request.session["user_id"] = user.id
    request.session["role"] = user.role
    return {"user": _user_dict(user)}


@router.post("/auth/logout")
async def logout(request: Request) -> dict:
    request.session.clear()
    return {"ok": True}


@router.get("/auth/me")
async def me(user: User | None = Depends(get_current_user)) -> dict:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return {"user": _user_dict(user)}


# --- Stores / dashboard -------------------------------------------------------

@router.get("/stores")
async def stores(
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = await dashboard_rows(session)
    return {
        "stores": [
            {
                "id": r.store.id,
                "mikrotik_id": r.store.mikrotik_id,
                "name": r.store.name,
                "subnet": r.store.subnet,
                "sim_number": r.store.sim_number,
                "mikrotik_host": r.store.mikrotik_host,
                "status": r.status,
                "balance": r.balance,
                "unit": r.unit,
                "checked_at": r.checked_at,
            }
            for r in rows
        ]
    }


@router.get("/stores/{store_id}/history")
async def store_history_endpoint(
    store_id: int,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    store = await session.get(Store, store_id)
    if store is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")
    snaps = await store_history(session, store_id)
    cons = await consumption_series(session, store_id)
    return {
        "store": {
            "id": store.id, "mikrotik_id": store.mikrotik_id, "name": store.name,
            "sim_number": store.sim_number, "mikrotik_host": store.mikrotik_host,
        },
        "snapshots": [
            {"checked_at": s.checked_at, "balance": s.balance, "unit": s.unit, "status": s.status}
            for s in snaps
        ],
        "consumption": [
            {"from_at": p.from_at, "to_at": p.to_at, "used": p.used} for p in cons
        ],
    }


@router.post("/refresh")
async def refresh(
    user: User = Depends(require_role(*CAN_ACT)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await run_refresh(session)
    return {
        "stores_total": result.stores_total,
        "snapshots_created": result.snapshots_created,
        "problem_store_ids": result.problem_store_ids,
    }


# --- Alerts -------------------------------------------------------------------

@router.get("/alerts")
async def alerts(
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    items = await active_alerts(session)
    return {
        "alerts": [
            {
                "id": a.id,
                "store_name": a.store.name,
                "severity": a.severity,
                "message": a.message,
                "sent_at": a.sent_at,
                "acknowledged": a.acknowledged_by is not None,
            }
            for a in items
        ]
    }


@router.post("/alerts/{alert_id}/ack")
async def ack(
    alert_id: int,
    user: User = Depends(require_role(*CAN_ACT)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await acknowledge_alert(session, alert_id, user_id=user.id)
    return {"ok": True}


# --- Users (superadmin) -------------------------------------------------------

class CreateUserBody(BaseModel):
    username: str
    password: str
    role: str = "viewer"
    email: str | None = None


class RoleBody(BaseModel):
    role: str


@router.get("/users")
async def users(
    user: User = Depends(require_role("superadmin")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (await session.execute(select(User).order_by(User.username))).scalars().all()
    return {"users": [_user_dict(u) for u in rows], "roles": list(USER_ROLES)}


@router.post("/users")
async def create_user_endpoint(
    body: CreateUserBody,
    user: User = Depends(require_role("superadmin")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if body.role not in USER_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Недопустимая роль")
    created = await create_user(
        session, body.username, body.password, role=body.role, email=body.email
    )
    return {"user": _user_dict(created)}


@router.post("/users/{user_id}/role")
async def change_role_endpoint(
    user_id: int,
    body: RoleBody,
    user: User = Depends(require_role("superadmin")),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if body.role not in USER_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Недопустимая роль")
    updated = await set_user_role(session, user_id, body.role)
    return {"user": _user_dict(updated)}
