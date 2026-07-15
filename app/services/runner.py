"""Сборка зависимостей пайплайна из конфига и его запуск (API + планировщик).

Архитектура v2: список магазинов — из сервиса OD; баланс интернета — с Mikrotik
магазина (по адресу mikrotik_host). Обе реализации пока заглушки (см. clients/od.py,
providers/balance.py) и подключаются реально без изменения этого кода.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.od import ODClient, StubODClient
from app.config import Settings, get_settings
from app.providers.balance import BalanceProvider, MikrotikBalanceProvider
from app.services.alerts import dispatch_alerts, make_telegram_notifier
from app.services.monitor import PipelineResult, run_pipeline


def build_store_source(settings: Settings) -> ODClient:
    # Реальный API OD пока недоступен → заглушка. См. clients/od.py.
    return StubODClient()


def build_balance_provider(settings: Settings) -> BalanceProvider:
    # Способ получения баланса с Mikrotik ещё не определён → fetch=None (нет данных).
    return MikrotikBalanceProvider(fetch=None)


async def run_refresh(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
    store_source: ODClient | None = None,
    provider: BalanceProvider | None = None,
    notifier=None,
) -> PipelineResult:
    settings = settings or get_settings()
    store_source = store_source or build_store_source(settings)
    provider = provider or build_balance_provider(settings)
    notifier = notifier or make_telegram_notifier(
        settings.telegram_bot_token, settings.telegram_chat_id
    )
    result = await run_pipeline(
        session,
        store_source,
        provider,
        low_threshold=settings.balance_low_threshold,
        unit=settings.balance_unit,
    )
    await dispatch_alerts(session, result.statuses, notifier)
    return result
