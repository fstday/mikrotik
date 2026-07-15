"""Данные для дашборда и отчётов (только чтение)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Alert, BalanceSnapshot, Store


@dataclass
class DashboardRow:
    store: Store
    status: str
    balance: float | None
    unit: str | None
    checked_at: datetime | None


async def _latest_snapshot(session: AsyncSession, store_id: int) -> BalanceSnapshot | None:
    return (
        await session.execute(
            select(BalanceSnapshot)
            .where(BalanceSnapshot.store_id == store_id)
            .order_by(BalanceSnapshot.checked_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def dashboard_rows(session: AsyncSession) -> list[DashboardRow]:
    stores = (
        await session.execute(
            select(Store).where(Store.is_active.is_(True)).order_by(Store.name)
        )
    ).scalars().all()
    rows: list[DashboardRow] = []
    for store in stores:
        snap = await _latest_snapshot(session, store.id)
        rows.append(
            DashboardRow(
                store=store,
                status=snap.status if snap else "unknown",
                balance=snap.balance if snap else None,
                unit=snap.unit if snap else None,
                checked_at=snap.checked_at if snap else None,
            )
        )
    return rows


async def store_history(
    session: AsyncSession, store_id: int, *, limit: int = 100
) -> list[BalanceSnapshot]:
    return list(
        (
            await session.execute(
                select(BalanceSnapshot)
                .where(BalanceSnapshot.store_id == store_id)
                .order_by(BalanceSnapshot.checked_at.desc())
                .limit(limit)
            )
        ).scalars().all()
    )


@dataclass
class ConsumptionPoint:
    from_at: datetime
    to_at: datetime
    used: float  # сколько израсходовано за период (в единицах баланса)


async def consumption_series(
    session: AsyncSession, store_id: int, *, limit: int = 100
) -> list[ConsumptionPoint]:
    """Расход трафика между последовательными замерами (для анализа истории).

    Баланс = остаток. Расход за период = остаток(раньше) − остаток(позже), если
    положительный. Отрицательная разница означает пополнение — пропускаем.
    """
    snaps = list(reversed(await store_history(session, store_id, limit=limit)))
    points: list[ConsumptionPoint] = []
    for prev, cur in zip(snaps, snaps[1:]):
        if prev.balance is None or cur.balance is None:
            continue
        used = prev.balance - cur.balance
        if used <= 0:
            continue  # пополнение или без изменений
        points.append(
            ConsumptionPoint(from_at=prev.checked_at, to_at=cur.checked_at, used=used)
        )
    return points


async def active_alerts(session: AsyncSession) -> list[Alert]:
    return list(
        (
            await session.execute(
                select(Alert)
                .options(selectinload(Alert.store))
                .where(Alert.resolved_at.is_(None))
                .order_by(Alert.sent_at.desc())
            )
        ).scalars().all()
    )
