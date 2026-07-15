"""Фоновые задачи проверки баланса.

Проверка одного магазина — это USSD плюс ожидание SMS, т.е. десятки секунд. Держать
на этом HTTP-запрос нельзя: выбор «все магазины» — это десятки минут. Поэтому кнопка
создаёт задачу, а интерфейс показывает прогресс и результаты по мере готовности.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.providers.balance import BalanceProvider
from app.services.monitor import check_store, load_active_stores


@dataclass
class StoreCheckResult:
    store_id: int
    code: str
    name: str
    status: str
    balance: float | None = None
    unit: str | None = None
    error: str | None = None


@dataclass
class BalanceTask:
    id: str
    total: int = 0
    done: int = 0
    finished: bool = False
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    results: list[StoreCheckResult] = field(default_factory=list)
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "total": self.total,
            "done": self.done,
            "finished": self.finished,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "results": [
                {
                    "store_id": r.store_id,
                    "code": r.code,
                    "name": r.name,
                    "status": r.status,
                    "balance": r.balance,
                    "unit": r.unit,
                    "error": r.error,
                }
                for r in self.results
            ],
        }


class BalanceTaskManager:
    """Реестр задач в памяти процесса.

    Проверки запускаются людьми вручную и живут минуты — переживать рестарт им не надо.
    """

    def __init__(self) -> None:
        self._tasks: dict[str, BalanceTask] = {}
        self._running: dict[str, asyncio.Task] = {}

    def get(self, task_id: str) -> BalanceTask | None:
        return self._tasks.get(task_id)

    def create(self) -> BalanceTask:
        task = BalanceTask(id=uuid.uuid4().hex)
        self._tasks[task.id] = task
        return task

    async def run(
        self,
        task: BalanceTask,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        provider: BalanceProvider,
        settings: Settings,
        store_ids: list[int] | None,
    ) -> None:
        semaphore = asyncio.Semaphore(settings.balance_max_concurrency)

        async def check_one(store_id: int) -> None:
            async with semaphore:
                async with session_factory() as session:
                    stores = await load_active_stores(session, [store_id])
                    if not stores:
                        return
                    status = await check_store(
                        session,
                        stores[0],
                        provider,
                        low_threshold=settings.balance_low_threshold,
                        unit=settings.balance_unit,
                    )
                    await session.commit()
                    task.results.append(
                        StoreCheckResult(
                            store_id=status.store_id,
                            code=status.code,
                            name=status.name,
                            status=status.status,
                            balance=status.balance,
                            unit=status.unit,
                            error=status.error,
                        )
                    )
                    task.done += 1

        try:
            async with session_factory() as session:
                stores = await load_active_stores(session, store_ids)
                ids = [s.id for s in stores]
            task.total = len(ids)
            await asyncio.gather(*(check_one(i) for i in ids))
        except Exception as exc:  # noqa: BLE001 — задача обязана завершиться со статусом
            task.error = str(exc)
        finally:
            task.finished = True
            task.finished_at = datetime.now(UTC)
            self._running.pop(task.id, None)

    def spawn(self, task: BalanceTask, **kwargs) -> None:
        self._running[task.id] = asyncio.create_task(self.run(task, **kwargs))


_manager = BalanceTaskManager()


def get_task_manager() -> BalanceTaskManager:
    return _manager
