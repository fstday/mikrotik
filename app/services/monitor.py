"""Монитор баланса: классификация статусов и проверка выбранных магазинов.

Магазины берутся из нашей БД — она единственный источник правды (сервис OD отменён).
Проверка запускается только вручную, по кнопке: каждый запрос — это реальный USSD
и SMS у оператора.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BalanceSnapshot, Store, now_utc
from app.providers.balance import BalanceProvider

PROBLEM_STATUSES = ("low", "zero")


def classify_status(
    balance: float | None, *, low_threshold: float, unsupported: bool = False
) -> str:
    """ok / low / zero / unknown / unsupported по значению баланса и порогу."""
    if unsupported:
        return "unsupported"
    if balance is None:
        return "unknown"
    if balance <= 0:
        return "zero"
    if balance < low_threshold:
        return "low"
    return "ok"


@dataclass
class StoreStatus:
    store_id: int
    code: str
    name: str
    status: str
    balance: float | None = None
    unit: str | None = None
    error: str | None = None


@dataclass
class PipelineResult:
    stores_total: int = 0
    snapshots_created: int = 0
    problem_store_ids: list[str] = field(default_factory=list)
    statuses: list[StoreStatus] = field(default_factory=list)


async def check_store(
    session: AsyncSession,
    store: Store,
    provider: BalanceProvider,
    *,
    low_threshold: float,
    unit: str,
) -> StoreStatus:
    """Снять баланс одного магазина и записать снимок в историю."""
    error: str | None = None
    try:
        result = await provider.get_balance(store)
    except Exception as exc:  # noqa: BLE001 — падение одного магазина не рушит пачку
        status = StoreStatus(
            store_id=store.id,
            code=store.code,
            name=store.name,
            status="unknown",
            error=str(exc),
        )
        session.add(
            BalanceSnapshot(
                store_id=store.id,
                balance=None,
                unit=unit,
                status="unknown",
                raw={"error": str(exc)},
                checked_at=now_utc(),
            )
        )
        return status

    status_value = classify_status(
        result.balance, low_threshold=low_threshold, unsupported=result.unsupported
    )
    # Оператора симки узнаём от самого роутера — колонка isp его не предсказывает.
    if result.sim_operator:
        store.sim_operator = result.sim_operator
    if result.sim_imsi:
        store.sim_imsi = result.sim_imsi

    session.add(
        BalanceSnapshot(
            store_id=store.id,
            balance=result.balance,
            unit=result.unit or unit,
            status=status_value,
            raw=result.raw,
            checked_at=now_utc(),
        )
    )
    return StoreStatus(
        store_id=store.id,
        code=store.code,
        name=store.name,
        status=status_value,
        balance=result.balance,
        unit=result.unit or unit,
        error=error,
    )


async def check_stores(
    session: AsyncSession,
    stores: list[Store],
    provider: BalanceProvider,
    *,
    low_threshold: float,
    unit: str,
) -> PipelineResult:
    """Проверить переданные магазины и сохранить снимки."""
    result = PipelineResult(stores_total=len(stores))
    for store in stores:
        status = await check_store(
            session, store, provider, low_threshold=low_threshold, unit=unit
        )
        result.snapshots_created += 1
        result.statuses.append(status)
        if status.status in PROBLEM_STATUSES:
            result.problem_store_ids.append(status.code)
    await session.commit()
    return result


async def load_active_stores(
    session: AsyncSession, store_ids: list[int] | None = None
) -> list[Store]:
    """Активные магазины: все либо только выбранные (кнопка «проверить»)."""
    query = select(Store).where(Store.is_active.is_(True))
    if store_ids is not None:
        query = query.where(Store.id.in_(store_ids))
    return list((await session.execute(query)).scalars().all())
