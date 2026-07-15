"""Pydantic-схемы обмена данными между слоями."""
from __future__ import annotations

from pydantic import BaseModel


class StoreInfo(BaseModel):
    """Магазин, полученный из Mikrotik (до сохранения в БД)."""

    mikrotik_id: str
    name: str
    subnet: str | None = None
    sim_number: str | None = None
    lte_interface: str | None = None
    mikrotik_host: str | None = None  # адрес роутера магазина (из OD)
    is_active: bool = True


class BalanceResult(BaseModel):
    """Ответ провайдера баланса (до классификации статуса монитором)."""

    balance: float | None = None
    unit: str | None = None  # MB/GB/UZS
    raw: dict | None = None
