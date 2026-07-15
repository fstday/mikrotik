"""Сквозной тест run_refresh: Mikrotik → sync → баланс → снимки → алерты."""
from sqlalchemy import select

from app.models import Alert, BalanceSnapshot
from app.providers.balance import BalanceProvider
from app.schemas import BalanceResult, StoreInfo
from app.services.runner import run_refresh


class FakeMikrotik:
    async def get_active_stores(self):
        return [
            StoreInfo(mikrotik_id="OLMA-001", name="Ok"),
            StoreInfo(mikrotik_id="OLMA-002", name="Zero"),
        ]


class FakeProvider(BalanceProvider):
    async def get_balance(self, store):
        bal = 100.0 if store.mikrotik_id == "OLMA-001" else 0.0
        return BalanceResult(balance=bal, unit="MB")


async def test_run_refresh_end_to_end_with_alert(db_session):
    sent = []

    async def notifier(text):
        sent.append(text)
        return True

    result = await run_refresh(
        db_session,
        store_source=FakeMikrotik(),
        provider=FakeProvider(),
        notifier=notifier,
    )

    assert result.stores_total == 2
    assert result.snapshots_created == 2
    assert result.problem_store_ids == ["OLMA-002"]

    snaps = (await db_session.execute(select(BalanceSnapshot))).scalars().all()
    assert len(snaps) == 2

    alerts = (await db_session.execute(select(Alert))).scalars().all()
    assert len(alerts) == 1
    assert alerts[0].severity == "zero"
    assert len(sent) == 1
