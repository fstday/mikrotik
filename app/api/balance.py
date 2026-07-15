"""Проверка баланса по кнопке + история и аналитика."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CAN_EDIT_STORES, client_ip, csrf_guard, get_config
from app.auth.security import require_role, require_user
from app.config import Settings
from app.db import get_session, get_sessionmaker
from app.models import Store, User
from app.services import audit
from app.services.balance_tasks import BalanceTaskManager, get_task_manager
from app.services.reports import consumption_series, fleet_analytics, store_history
from app.services.runner import build_balance_provider

router = APIRouter(tags=["balance"])


class CheckBody(BaseModel):
    store_ids: list[int] | None = None
    all: bool = False


@router.post("/balance/check", dependencies=[Depends(csrf_guard)])
async def start_check(
    body: CheckBody,
    request: Request,
    user: User = Depends(require_role(*CAN_EDIT_STORES)),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_config),
    manager: BalanceTaskManager = Depends(get_task_manager),
) -> dict:
    """Запустить проверку выбранных магазинов (или всех) — вернуть id задачи."""
    if not body.all and not body.store_ids:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Выберите магазины или укажите all=true"
        )
    store_ids = None if body.all else body.store_ids
    task = manager.create()
    manager.spawn(
        task,
        session_factory=get_sessionmaker(),
        provider=build_balance_provider(settings),
        settings=settings,
        store_ids=store_ids,
    )
    await audit.record(
        session,
        actor=user,
        action=audit.ACTION_BALANCE_CHECK,
        details={"all": body.all, "count": len(store_ids) if store_ids else None},
        ip=client_ip(request),
    )
    return {"task_id": task.id}


@router.get("/balance/tasks/{task_id}")
async def task_progress(
    task_id: str,
    user: User = Depends(require_user),
    manager: BalanceTaskManager = Depends(get_task_manager),
) -> dict:
    task = manager.get(task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Задача не найдена")
    return task.as_dict()


@router.get("/stores/{store_id}/balance/history")
async def balance_history(
    store_id: int,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    store = await session.get(Store, store_id)
    if store is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Магазин не найден")
    snapshots = await store_history(session, store_id)
    consumption = await consumption_series(session, store_id)
    return {
        "store": {"id": store.id, "code": store.code, "name": store.name},
        "snapshots": [
            {
                "checked_at": s.checked_at,
                "balance": s.balance,
                "unit": s.unit,
                "status": s.status,
            }
            for s in snapshots
        ],
        "consumption": [
            {"from_at": p.from_at, "to_at": p.to_at, "used": p.used}
            for p in consumption
        ],
    }


@router.get("/analytics/fleet")
async def analytics(
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    return await fleet_analytics(session)
