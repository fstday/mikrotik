"""Выбор провайдера баланса под оператора конкретной SIM."""
from __future__ import annotations

from app.config import Settings
from app.providers.balance import BalanceProvider, NullBalanceProvider
from app.providers.operators import OPERATORS, OperatorSpec, resolve_operator

__all__ = [
    "OPERATORS",
    "OperatorSpec",
    "BalanceProviderRegistry",
    "build_provider_registry",
    "resolve_operator",
]


class BalanceProviderRegistry(BalanceProvider):
    """Диспетчер: делегирует провайдеру, который умеет оператора этой симки.

    Реализован только Uzmobile — единственный, чей механизм подтверждён на живом
    железе (и это ~62% флота). Оператора симки заранее мы не знаем: его сообщает сам
    роутер при проверке, поэтому по умолчанию идём через Uzmobile-провайдер — он
    спросит модем и честно вернёт unsupported, если оператор другой.
    """

    def __init__(self, providers: dict[str, BalanceProvider]) -> None:
        self._providers = providers

    def _pick(self, store) -> BalanceProvider | None:
        # Ручное переопределение (напр. проводной Comnet, но симка Uzmobile).
        override = getattr(store, "balance_provider", None)
        if override:
            return self._providers.get(override)
        spec = resolve_operator(
            imsi=getattr(store, "sim_imsi", None),
            operator_name=getattr(store, "sim_operator", None),
        )
        if spec is None:
            return None
        return self._providers.get(spec.key)

    async def get_balance(self, store):
        provider = self._pick(store)
        if provider is None:
            provider = self._providers.get("uzmobile") or NullBalanceProvider(
                "оператор SIM не определён"
            )
        return await provider.get_balance(store)


def build_provider_registry(settings: Settings) -> BalanceProvider:
    from app.providers.uztelecom import UzmobileUssdBalanceProvider

    return BalanceProviderRegistry({"uzmobile": UzmobileUssdBalanceProvider(settings)})
