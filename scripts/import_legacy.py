#!/usr/bin/env python3
"""Разовый импорт данных выключаемого сайта network_inventory.

Вся логика — в app/legacy/ (там её покрывают тесты); здесь только разбор аргументов.

Пути указываются явно и НЕ имеют значений по умолчанию: legacy-данные живут вне
репозитория (~/legacy/), потому что inventory.db содержит 405 паролей роутеров.

Пример:
    LEGACY_FERNET_KEY=... FERNET_KEY=... ./venv/bin/python scripts/import_legacy.py \\
        --sqlite ~/legacy/network_inventory/inventory.db \\
        --xlsx ~/legacy/network_inventory/Full_Network_Inventory.xlsx \\
        --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.crypto import PasswordCipher  # noqa: E402
from app.db import get_sessionmaker  # noqa: E402
from app.legacy.importer import import_legacy  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite", required=True, help="путь к legacy inventory.db")
    parser.add_argument("--xlsx", help="путь к Full_Network_Inventory.xlsx (лист «кассы»)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="посчитать и показать отчёт, ничего не записывая",
    )
    return parser.parse_args()


async def main() -> int:
    args = parse_args()

    legacy_key = os.environ.get("LEGACY_FERNET_KEY")
    new_key = os.environ.get("FERNET_KEY")
    if not legacy_key:
        print("LEGACY_FERNET_KEY не задан — пароли роутеров не расшифровать.", file=sys.stderr)
        return 2
    if not new_key:
        print("FERNET_KEY не задан — пароли роутеров нечем зашифровать заново.", file=sys.stderr)
        return 2

    async with get_sessionmaker()() as session:
        report = await import_legacy(
            session,
            sqlite_path=os.path.expanduser(args.sqlite),
            xlsx_path=os.path.expanduser(args.xlsx) if args.xlsx else None,
            legacy_cipher=PasswordCipher(legacy_key),
            new_cipher=PasswordCipher(new_key),
            dry_run=args.dry_run,
        )

    print(report.as_text())
    if args.dry_run:
        print("\n--- ПРОБНЫЙ ПРОГОН: в базу ничего не записано ---")
    if report.conflicts:
        print("\nЕсть конфликты — подтвердите их с человеком до боевого прогона.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
