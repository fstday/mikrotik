"""Сборка зависимостей проверки баланса из конфига и её запуск.

Магазины — из нашей БД. Баланс — с роутера магазина по его gateway_ip, всегда под
ОДНИМ общим сервисным кредом (settings.mikrotik_svc_user/password); пароль самого
магазина для этого не используется никогда — он хранится для людей.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.providers.balance import BalanceProvider
from app.providers.registry import build_provider_registry
from app.services.alerts import dispatch_alerts, make_telegram_notifier
from app.services.monitor import PipelineResult, check_stores, load_active_stores


def build_balance_provider(settings: Settings) -> BalanceProvider:
    return build_provider_registry(settings)


async def run_check(
    session: AsyncSession,
    *,
    store_ids: list[int] | None = None,
    settings: Settings | None = None,
    provider: BalanceProvider | None = None,
    notifier=None,
) -> PipelineResult:
    """Проверить баланс выбранных магазинов (или всех активных)."""
    settings = settings or get_settings()
    provider = provider or build_balance_provider(settings)
    notifier = notifier or make_telegram_notifier(
        settings.telegram_bot_token, settings.telegram_chat_id
    )
    stores = await load_active_stores(session, store_ids)
    result = await check_stores(
        session,
        stores,
        provider,
        low_threshold=settings.balance_low_threshold,
        unit=settings.balance_unit,
    )
    await dispatch_alerts(session, result.statuses, notifier)
    return result
