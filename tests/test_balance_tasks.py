"""Фоновые задачи проверки баланса: прогресс, параллельность, устойчивость."""
from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.models import BalanceSnapshot, Store
from app.providers.balance import BalanceProvider
from app.schemas import BalanceResult
from app.services.balance_tasks import BalanceTaskManager


class SlowProvider(BalanceProvider):
    """Считает, сколько проверок шло одновременно — так видно работу семафора."""

    def __init__(self, balance=1000.0):
        self.concurrent = 0
        self.max_concurrent = 0
        self._balance = balance

    async def get_balance(self, store):
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        await asyncio.sleep(0)
        self.concurrent -= 1
        return BalanceResult(balance=self._balance, unit="MB")


class BoomProvider(BalanceProvider):
    async def get_balance(self, store):
        raise RuntimeError("роутер не отвечает")


@pytest.fixture
async def many_stores(db_session):
    stores = [
        Store(code=f"S{i}", name=f"S{i}", region="Toshkent", gateway_ip=f"10.0.0.{i}")
        for i in range(5)
    ]
    db_session.add_all(stores)
    await db_session.commit()
    return stores


class TestTaskLifecycle:
    async def test_task_completes_with_results(self, session_factory, many_stores, settings):
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=None,
        )
        assert task.finished is True
        assert task.total == 5
        assert task.done == 5
        assert len(task.results) == 5
        assert task.finished_at is not None

    async def test_progress_is_visible(self, session_factory, many_stores, settings):
        """Интерфейс показывает «12 из 40» — прогресс должен считаться по ходу."""
        manager = BalanceTaskManager()
        task = manager.create()
        assert task.done == 0
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=None,
        )
        assert task.done == task.total

    async def test_selected_stores_only(self, session_factory, many_stores, settings):
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=[many_stores[0].id, many_stores[1].id],
        )
        assert task.total == 2
        assert {r.code for r in task.results} == {"S0", "S1"}

    async def test_snapshots_persisted(self, session_factory, many_stores, settings, db_session):
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(balance=35829.0),
            settings=settings,
            store_ids=None,
        )
        snaps = (await db_session.execute(select(BalanceSnapshot))).scalars().all()
        assert len(snaps) == 5
        assert all(s.balance == 35829.0 for s in snaps)

    async def test_respects_concurrency_limit(self, session_factory, many_stores, settings):
        settings.balance_max_concurrency = 2
        provider = SlowProvider()
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=provider,
            settings=settings,
            store_ids=None,
        )
        assert provider.max_concurrent <= 2

    async def test_task_dict_shape(self, session_factory, many_stores, settings):
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=[many_stores[0].id],
        )
        data = task.as_dict()
        assert data["total"] == 1 and data["finished"] is True
        assert data["results"][0]["code"] == "S0"


class TestResilience:
    async def test_provider_failure_does_not_kill_task(
        self, session_factory, many_stores, settings
    ):
        """Один недоступный роутер не должен рушить проверку всей пачки."""
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=BoomProvider(),
            settings=settings,
            store_ids=None,
        )
        assert task.finished is True
        assert task.done == 5
        assert all(r.status == "unknown" for r in task.results)
        assert all("не отвечает" in r.error for r in task.results)

    async def test_empty_selection_finishes(self, session_factory, settings):
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=[],
        )
        assert task.finished is True
        assert task.total == 0

    async def test_missing_store_skipped(self, session_factory, settings):
        manager = BalanceTaskManager()
        task = manager.create()
        await manager.run(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=[999],
        )
        assert task.total == 0


class TestManager:
    def test_get_unknown_returns_none(self):
        assert BalanceTaskManager().get("нет-такой") is None

    def test_create_registers_task(self):
        manager = BalanceTaskManager()
        task = manager.create()
        assert manager.get(task.id) is task

    async def test_spawn_runs_in_background(self, session_factory, many_stores, settings):
        manager = BalanceTaskManager()
        task = manager.create()
        manager.spawn(
            task,
            session_factory=session_factory,
            provider=SlowProvider(),
            settings=settings,
            store_ids=None,
        )
        for _ in range(200):
            if task.finished:
                break
            await asyncio.sleep(0.01)
        assert task.finished is True
        assert task.done == 5


class TestApiIntegration:
    async def test_check_returns_task_id_and_progress(self, client, login_as, store):
        await login_as("engineer")
        resp = await client.post("/api/balance/check", json={"store_ids": [store.id]})
        assert resp.status_code == 200
        task_id = resp.json()["task_id"]

        progress = await client.get(f"/api/balance/tasks/{task_id}")
        assert progress.status_code == 200
        assert progress.json()["id"] == task_id

    async def test_check_requires_selection(self, client, login_as, store):
        await login_as("engineer")
        resp = await client.post("/api/balance/check", json={})
        assert resp.status_code == 400

    async def test_unknown_task_404(self, client, login_as):
        await login_as("engineer")
        assert (await client.get("/api/balance/tasks/нет")).status_code == 404
