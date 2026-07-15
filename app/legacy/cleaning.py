"""Очистка legacy-значений.

Старый импорт читал Excel через pandas с dtype=str, поэтому пустые ячейки приезжали
в базу строкой 'nan' (isp — 35 строк, login_internet — 35, simcard — 34,
anydesk_id — 27). Проверка `str(x) or ""` от этого не спасала: NaN истинен.
"""
from __future__ import annotations

# Значения, которые на самом деле означают «пусто».
_JUNK = {"", "nan", "none", "null", "-", "—", "n/a", "не указано"}


def clean_str(value) -> str | None:
    """Привести значение к строке или None, вычистив мусор legacy-импорта."""
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in _JUNK:
        return None
    return text


def normalize_code(value) -> str | None:
    """Канонический код магазина: без пробелов, в верхнем регистре.

    Источники расходятся в регистре (Dz1 в БД против DZ1 в листе «кассы»), а также
    встречаются пробелы по краям (`M69 `, `M86 `).
    """
    text = clean_str(value)
    return text.upper() if text else None


def clean_float_like(value) -> str | None:
    """Числа из Excel приезжают как `1478373011.0` или `7.70760118E8`.

    Это AnyDesk ID и номера симок — их надо вернуть в человеческий вид.
    """
    text = clean_str(value)
    if text is None:
        return None
    try:
        number = float(text)
    except ValueError:
        return text  # уже нормальная строка, например «77 0760118»
    if number.is_integer():
        return str(int(number))
    return text
