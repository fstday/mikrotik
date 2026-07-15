"""Справочник мобильных операторов Узбекистана и их USSD-кодов остатка интернета.

Отдельный модуль без зависимостей: его импортируют и реестр провайдеров, и сами
провайдеры — иначе получается цикл.

Оператора конкретной симки определяет РОУТЕР (`/interface lte monitor` отдаёт IMSI),
а не колонка `isp` в инвентаре: `isp` описывает проводной канал магазина и оператора
симки не предсказывает.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OperatorSpec:
    key: str
    title: str
    mcc_mnc: str
    # USSD-код запроса остатка интернета.
    ussd: str
    # Проверен ли механизм на живом железе. Для непроверенных неизвестно даже то,
    # приходит ответ inline-USSD или отдельной SMS, и в каком формате.
    verified: bool


UZMOBILE_USSD = "*100*2#"

# MCC 434 = Узбекистан.
OPERATORS: tuple[OperatorSpec, ...] = (
    OperatorSpec("uzmobile", "Uzmobile (UzTelecom)", "434-08", UZMOBILE_USSD, True),
    OperatorSpec("beeline", "Beeline (Unitel)", "434-04", "*103#", False),
    OperatorSpec("ucell", "Ucell (Coscom)", "434-05", "*107#", False),
    OperatorSpec("mobiuz", "Mobiuz (UMS)", "434-07", "*102#", False),
)

_BY_MCC_MNC = {op.mcc_mnc: op for op in OPERATORS}
_BY_KEY = {op.key: op for op in OPERATORS}

# Как оператор представляется в сети / в поле отправителя SMS.
_NAME_HINTS = {
    "uzmobile": ("uzmobile", "uztelecom", "uz mobile"),
    "beeline": ("beeline", "unitel"),
    "ucell": ("ucell", "coscom"),
    "mobiuz": ("mobiuz", "ums"),
}


def imsi_to_mcc_mnc(imsi: str | None) -> str | None:
    """IMSI → 'MCC-MNC'. В Узбекистане MNC двузначный."""
    if not imsi:
        return None
    digits = "".join(ch for ch in str(imsi) if ch.isdigit())
    if len(digits) < 5:
        return None
    return f"{digits[:3]}-{digits[3:5]}"


def resolve_operator(
    *, imsi: str | None = None, operator_name: str | None = None
) -> OperatorSpec | None:
    """Определить оператора по IMSI (надёжно) либо по имени сети (запасной путь)."""
    spec = _BY_MCC_MNC.get(imsi_to_mcc_mnc(imsi) or "")
    if spec is not None:
        return spec
    if operator_name:
        lowered = str(operator_name).lower()
        for key, hints in _NAME_HINTS.items():
            if any(hint in lowered for hint in hints):
                return _BY_KEY[key]
    return None
