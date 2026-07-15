"""Этап 4 (TDD): синхронизация магазинов из Mikrotik в БД (upsert/деактивация)."""
from sqlalchemy import select

from app.models import Store
from app.schemas import StoreInfo
from app.services.sync import sync_stores


def _info(mid: str, name: str, **kw) -> StoreInfo:
    return StoreInfo(mikrotik_id=mid, name=name, **kw)


async def test_sync_inserts_new_stores(db_session):
    result = await sync_stores(
        db_session,
        [
            _info("OLMA-001", "Olma Chilanzar", subnet="10.6.10.0/24", sim_number="+998901112233"),
            _info("OLMA-002", "Olma Yunusabad"),
        ],
    )
    assert result.created == 2
    assert result.updated == 0
    assert result.deactivated == 0

    stores = (await db_session.execute(select(Store).order_by(Store.mikrotik_id))).scalars().all()
    assert [s.mikrotik_id for s in stores] == ["OLMA-001", "OLMA-002"]
    assert stores[0].is_active is True
    assert stores[0].last_seen_at is not None
    assert stores[0].sim_number == "+998901112233"


async def test_sync_updates_existing_store(db_session):
    await sync_stores(db_session, [_info("OLMA-001", "Old Name", sim_number="+998900000000")])
    first = (await db_session.execute(select(Store))).scalar_one()
    first_seen = first.last_seen_at

    result = await sync_stores(
        db_session, [_info("OLMA-001", "New Name", sim_number="+998901112233")]
    )
    assert result.created == 0
    assert result.updated == 1

    await db_session.refresh(first)
    assert first.name == "New Name"
    assert first.sim_number == "+998901112233"
    assert first.last_seen_at >= first_seen


async def test_sync_deactivates_missing_stores(db_session):
    await sync_stores(db_session, [_info("OLMA-001", "A"), _info("OLMA-002", "B")])

    # во втором опросе OLMA-002 пропал (отключён/disabled)
    result = await sync_stores(db_session, [_info("OLMA-001", "A")])
    assert result.deactivated == 1

    gone = (
        await db_session.execute(select(Store).where(Store.mikrotik_id == "OLMA-002"))
    ).scalar_one()
    assert gone.is_active is False

    still = (
        await db_session.execute(select(Store).where(Store.mikrotik_id == "OLMA-001"))
    ).scalar_one()
    assert still.is_active is True


async def test_sync_reactivates_returning_store(db_session):
    await sync_stores(db_session, [_info("OLMA-001", "A")])
    await sync_stores(db_session, [])  # пропал → деактивирован
    result = await sync_stores(db_session, [_info("OLMA-001", "A")])  # вернулся

    assert result.updated == 1
    store = (await db_session.execute(select(Store))).scalar_one()
    assert store.is_active is True
