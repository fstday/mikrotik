"""Чтение листа «кассы» из Full_Network_Inventory.xlsx.

Это единственный источник РЕАЛЬНЫХ IP касс, микротиков и CCTV: в legacy-базе
cash1_ip/cash2_ip содержат не адреса, а DNS-имена, которые скрипт set_cash_dns.py
сгенерировал по шаблону `cash1.<код>.xrnet.dc` для всех подряд.

openpyxl, а не pandas: тут 1420 строк, а pandas — 50 МБ зависимостей и именно он
породил строки 'nan' в старой базе.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from app.legacy.cleaning import clean_str, normalize_code

CASH_SHEET = "кассы"
REVIEW_SHEET = "Надо менять IP на кассах"

# «Устройство» в листе → наш kind.
DEVICE_KIND_MAP = {
    "касса 1": "cash1",
    "касса 2": "cash2",
    "mikrotik": "mikrotik",
    "cctv": "cctv",
}


@dataclass
class CashRecord:
    code: str
    kind: str
    dns_name: str | None
    ip_address: str | None


def read_cash_sheet(path: str | Path) -> list[CashRecord]:
    """Прочитать лист «кассы».

    Особенности листа: строка 1 — баннер-заголовок, реальная шапка на строке 2;
    код магазина проставлен только в первой строке каждой четвёрки, дальше пусто —
    нужен forward-fill.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Не найден Excel-инвентарь: {path}")

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if CASH_SHEET not in workbook.sheetnames:
            return []
        sheet = workbook[CASH_SHEET]
        records: list[CashRecord] = []
        current_code: str | None = None
        for index, row in enumerate(sheet.iter_rows(values_only=True), start=1):
            if index <= 2:  # баннер + шапка
                continue
            if not row or len(row) < 4:
                continue
            code = normalize_code(row[0])
            if code:
                current_code = code  # forward-fill: дальше строки идут без кода
            device = clean_str(row[1])
            if not current_code or not device:
                continue
            kind = DEVICE_KIND_MAP.get(device.strip().lower())
            if not kind:
                continue
            records.append(
                CashRecord(
                    code=current_code,
                    kind=kind,
                    dns_name=clean_str(row[2]),
                    ip_address=clean_str(row[3]),
                )
            )
        return records
    finally:
        workbook.close()


def read_review_sheet(path: str | Path) -> set[str]:
    """Коды магазинов, у которых человек пометил IP касс как устаревшие.

    Их нельзя импортировать молча как правду — в интерфейсе нужен бейдж.
    """
    path = Path(path)
    if not path.exists():
        return set()
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if REVIEW_SHEET not in workbook.sheetnames:
            return set()
        sheet = workbook[REVIEW_SHEET]
        codes: set[str] = set()
        for index, row in enumerate(sheet.iter_rows(values_only=True), start=1):
            if index == 1 or not row:  # шапка
                continue
            code = normalize_code(row[0])
            if code and code.lower() != "store":
                codes.add(code)
        return codes
    finally:
        workbook.close()
