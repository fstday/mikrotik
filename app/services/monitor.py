"""Монитор баланса: классификация статусов и полный пайплайн проверки."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BalanceSnapshot, Store, now_utc
from app.providers.balance import BalanceProvider
from app.services.sync import sync_stores

PROBLEM_STATUSES = ("low", "zero")


def classify_status(balance: float | None, *, low_threshold: float) -> str:
    """ok / low / zero / unknown по значению баланса и порогу."""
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
    mikrotik_id: str
    name: str
    status: str
    balance: float | None = None


@dataclass
class PipelineResult:
    stores_total: int = 0
    snapshots_created: int = 0
    problem_store_ids: list[str] = field(default_factory=list)
    statuses: list[StoreStatus] = field(default_factory=list)


async def run_pipeline(
    session: AsyncSession,
    store_source,
    provider: BalanceProvider,
    *,
    low_threshold: float,
    unit: str,
) -> PipelineResult:
    """Список магазинов (OD) → синхронизация → баланс (Mikrotik) → снимки в БД."""
    stores_info = await store_source.get_active_stores()
    await sync_stores(session, stores_info)

    active = (
        (await session.execute(select(Store).where(Store.is_active.is_(True))))
        .scalars()
        .all()
    )

    result = PipelineResult(stores_total=len(active))
    now = now_utc()
    for store in active:
        balance_result = await provider.get_balance(store)
        status = classify_status(balance_result.balance, low_threshold=low_threshold)
        session.add(
            BalanceSnapshot(
                store_id=store.id,
                balance=balance_result.balance,
                unit=balance_result.unit or unit,
                status=status,
                raw=balance_result.raw,
                checked_at=now,
            )
        )
        result.snapshots_created += 1
        result.statuses.append(
            StoreStatus(
                store_id=store.id,
                mikrotik_id=store.mikrotik_id,
                name=store.name,
                status=status,
                balance=balance_result.balance,
            )
        )
        if status in PROBLEM_STATUSES:
            result.problem_store_ids.append(store.mikrotik_id)

    await session.commit()
    return result
