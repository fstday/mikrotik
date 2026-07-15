"""Базовый интерфейс провайдера баланса (остатка интернета на SIM).

Конкретные реализации — в app/providers/uztelecom.py; выбор провайдера под оператора
конкретной симки — в app/providers/registry.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.schemas import BalanceResult


class BalanceProvider(ABC):
    @abstractmethod
    async def get_balance(self, store) -> BalanceResult:
        """Вернуть текущий остаток интернета на SIM магазина."""
        raise NotImplementedError


class NullBalanceProvider(BalanceProvider):
    """Оператор симки нам неизвестен или его USSD-код ещё не реализован.

    Возвращает unsupported — это честное «не поддерживается», а не «нет данных»:
    такой магазин не алертит и отдельно помечен в интерфейсе.
    """

    def __init__(self, reason: str = "оператор не поддерживается") -> None:
        self._reason = reason

    async def get_balance(self, store) -> BalanceResult:
        return BalanceResult(
            balance=None,
            unit=None,
            unsupported=True,
            raw={"provider": "null", "reason": self._reason},
        )
