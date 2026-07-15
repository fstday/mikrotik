"""Провайдер баланса SIM — точка интеграции с внешним сервисом оператора.

Реальный API оператора пока недоступен, поэтому активен `PendingBalanceProvider`
(возвращает «нет данных»). Когда появятся доки — добавить
`OperatorApiBalanceProvider(BalanceProvider)` и переключить в конфиге; остальной код
не меняется.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.schemas import BalanceResult, StoreInfo

# Store из models тоже подходит по «утиной типизации» (нужны атрибуты mikrotik_id и т.п.)
StoreLike = StoreInfo


class BalanceProvider(ABC):
    @abstractmethod
    async def get_balance(self, store) -> BalanceResult:
        """Вернуть текущий баланс SIM магазина."""
        raise NotImplementedError


class PendingBalanceProvider(BalanceProvider):
    """Заглушка до подключения реального источника баланса: данных нет."""

    async def get_balance(self, store) -> BalanceResult:
        return BalanceResult(balance=None, unit=None, raw={"provider": "pending"})


class MikrotikBalanceProvider(BalanceProvider):
    """Баланс (остаток интернета) с роутера магазина.

    Конкретный способ получения (USSD `AT+CUSD` или счётчики трафика LTE) ещё не
    определён — задаётся функцией `fetch`, принимающей адрес роутера магазина и
    возвращающей BalanceResult. Пока fetch не задан, возвращаем «нет данных»,
    но за балансом уже ходим по per-store `mikrotik_host`.
    """

    def __init__(self, fetch=None) -> None:
        self._fetch = fetch

    async def get_balance(self, store) -> BalanceResult:
        host = getattr(store, "mikrotik_host", None)
        if self._fetch is None or not host:
            return BalanceResult(
                balance=None, unit=None, raw={"provider": "mikrotik-pending", "host": host}
            )
        return await self._fetch(host)
