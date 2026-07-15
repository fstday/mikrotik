"""Синхронизация списка магазинов из Mikrotik в БД."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Store, now_utc
from app.schemas import StoreInfo


@dataclass
class SyncResult:
    created: int = 0
    updated: int = 0
    deactivated: int = 0


async def sync_stores(session: AsyncSession, stores: list[StoreInfo]) -> SyncResult:
    """Upsert магазинов; отсутствующие в списке активные — деактивируются."""
    result = SyncResult()
    now = now_utc()

    existing = {
        s.mikrotik_id: s
        for s in (await session.execute(select(Store))).scalars().all()
    }
    incoming_ids: set[str] = set()

    for info in stores:
        incoming_ids.add(info.mikrotik_id)
        store = existing.get(info.mikrotik_id)
        if store is None:
            session.add(
                Store(
                    mikrotik_id=info.mikrotik_id,
                    name=info.name,
                    subnet=info.subnet,
                    sim_number=info.sim_number,
                    lte_interface=info.lte_interface,
                    mikrotik_host=info.mikrotik_host,
                    is_active=True,
                    last_seen_at=now,
                )
            )
            result.created += 1
        else:
            store.name = info.name
            store.subnet = info.subnet
            store.sim_number = info.sim_number
            store.lte_interface = info.lte_interface
            store.mikrotik_host = info.mikrotik_host
            store.is_active = True
            store.last_seen_at = now
            result.updated += 1

    for mikrotik_id, store in existing.items():
        if mikrotik_id not in incoming_ids and store.is_active:
            store.is_active = False
            result.deactivated += 1

    await session.commit()
    return result
