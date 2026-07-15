"""APScheduler: периодический запуск пайплайна проверки баланса."""
from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.db import get_sessionmaker
from app.services.monitor import PipelineResult
from app.services.runner import run_refresh

logger = logging.getLogger(__name__)


async def run_scheduled_refresh(
    *, session_factory=None, **runner_kwargs
) -> PipelineResult:
    """Открыть сессию и выполнить полный цикл проверки (для джоба и тестов)."""
    factory = session_factory or get_sessionmaker()
    async with factory() as session:
        return await run_refresh(session, **runner_kwargs)


async def _job() -> None:
    try:
        result = await run_scheduled_refresh()
        logger.info(
            "Плановая проверка: магазинов=%s, снимков=%s, проблемных=%s",
            result.stores_total,
            result.snapshots_created,
            len(result.problem_store_ids),
        )
    except Exception:  # noqa: BLE001 — джоб не должен ронять планировщик
        logger.exception("Ошибка плановой проверки баланса")


def create_scheduler(interval_minutes: int) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(_job, "interval", minutes=interval_minutes, id="balance_refresh")
    return scheduler
