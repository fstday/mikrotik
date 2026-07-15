"""Этап 9 (TDD): планировщик — регистрация джоба и детерминированный запуск."""
from datetime import timedelta

from sqlalchemy import select

from app.models import BalanceSnapshot
from app.providers.balance import BalanceProvider
from app.schemas import BalanceResult, StoreInfo
from app.scheduler import create_scheduler, run_scheduled_refresh


class FakeMikrotik:
    async def get_active_stores(self):
        return [StoreInfo(mikrotik_id="OLMA-001", name="Store")]


class FakeProvider(BalanceProvider):
    async def get_balance(self, store):
        return BalanceResult(balance=50.0, unit="MB")


def test_create_scheduler_registers_interval_job():
    scheduler = create_scheduler(interval_minutes=15)
    jobs = scheduler.get_jobs()
    assert len(jobs) == 1
    assert jobs[0].trigger.interval == timedelta(minutes=15)


async def test_run_scheduled_refresh_creates_snapshots(session_factory):
    async def notifier(text):
        return True

    result = await run_scheduled_refresh(
        session_factory=session_factory,
        store_source=FakeMikrotik(),
        provider=FakeProvider(),
        notifier=notifier,
    )
    assert result.snapshots_created == 1

    async with session_factory() as s:
        snaps = (await s.execute(select(BalanceSnapshot))).scalars().all()
        assert len(snaps) == 1
