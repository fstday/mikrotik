"""Клиент сервиса OD — источник списка активных магазинов.

Реальный API OD пока недоступен, поэтому активна StubODClient (небольшой локальный
список для сквозной проверки). Когда появятся доки — добавить HttpODClient(ODClient)
и переключить в конфиге; остальной код не меняется.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.schemas import StoreInfo


class ODClient(ABC):
    @abstractmethod
    async def get_active_stores(self) -> list[StoreInfo]:
        """Вернуть список активных магазинов с адресом роутера каждого."""
        raise NotImplementedError


# Демо-набор: один Mikrotik на магазин (mikrotik_host у каждого свой).
_STUB_STORES = [
    StoreInfo(
        mikrotik_id="OLMA-001",
        name="Olma Chilanzar",
        sim_number="+998901112233",
        lte_interface="lte1",
        mikrotik_host="10.6.149.1",
    ),
    StoreInfo(
        mikrotik_id="OLMA-002",
        name="Olma Yunusabad",
        sim_number="+998901112244",
        lte_interface="lte1",
        mikrotik_host="10.6.149.2",
    ),
]


class StubODClient(ODClient):
    """Временный источник магазинов до появления реального API OD."""

    def __init__(self, stores: list[StoreInfo] | None = None) -> None:
        self._stores = stores if stores is not None else list(_STUB_STORES)

    async def get_active_stores(self) -> list[StoreInfo]:
        return list(self._stores)
