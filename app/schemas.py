"""Pydantic-схемы обмена данными между слоями."""
from __future__ import annotations

from pydantic import BaseModel


class BalanceResult(BaseModel):
    """Ответ провайдера баланса (до классификации статуса монитором)."""

    balance: float | None = None
    unit: str | None = None  # MB/GB
    raw: dict | None = None
    # Оператор симки, как его назвал сам роутер (/interface lte monitor).
    sim_operator: str | None = None
    sim_imsi: str | None = None
    # Провайдер не умеет этого оператора — это не «нет данных», алертить не надо.
    unsupported: bool = False
