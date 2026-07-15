"""APScheduler: периодический ping-мониторинг.

Баланс здесь НЕ проверяется: каждый замер — это реальный USSD и SMS у оператора,
поэтому проверка запускается только вручную, кнопкой (см. app/api/balance.py).
"""
from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import Settings
from app.db import get_sessionmaker
from app.services.ping import ping_job

logger = logging.getLogger(__name__)


async def run_scheduled_ping(settings: Settings, *, session_factory=None) -> dict:
    factory = session_factory or get_sessionmaker()
    return await ping_job(factory, settings)


def create_scheduler(settings: Settings) -> AsyncIOScheduler:
    async def _job() -> None:
        try:
            result = await run_scheduled_ping(settings)
            logger.info(
                "Ping: проверено=%s, онлайн=%s, офлайн=%s",
                result["checked"],
                result["online"],
                result["offline"],
            )
        except Exception:  # noqa: BLE001 — джоб не должен ронять планировщик
            logger.exception("Ошибка ping-мониторинга")

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        _job, "interval", seconds=settings.ping_interval_seconds, id="ping_sweep"
    )
    return scheduler
