"""Импорт legacy-данных в нашу схему.

База — inventory.db (superset: там есть регион Bukhara, лишние Andijon-магазины,
шифрованные пароли и updated_by). Сверху обогащаем листом «кассы» — единственным
источником реальных IP касс и CCTV.

Идемпотентен: ключ — stores.code. Повторный запуск ничего не дублирует.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import PasswordCipher
from app.legacy.excel_source import CashRecord, read_cash_sheet, read_review_sheet
from app.legacy.sqlite_source import LegacyDevice, LegacyUser, read_legacy_db
from app.models import Store, StoreDevice, User, now_utc

# Поля, которые сливаем при дубле кода магазина.
_MERGE_FIELDS = (
    "region", "gateway_ip", "mikrotik_dns", "anydesk_id", "login_mikrotik",
    "isp", "login_internet", "sim_number", "cash1_dns", "cash2_dns", "updated_by",
)


@dataclass
class Conflict:
    code: str
    field: str
    kept: str | None
    dropped: str | None
    source: str


@dataclass
class ImportReport:
    stores_created: int = 0
    stores_updated: int = 0
    devices_created: int = 0
    devices_updated: int = 0
    users_created: int = 0
    users_skipped: int = 0
    merged_duplicates: list[str] = field(default_factory=list)
    sheet_only_stores: list[str] = field(default_factory=list)
    db_only_stores: list[str] = field(default_factory=list)
    needs_review: list[str] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)

    def as_text(self) -> str:
        lines = [
            f"Магазинов создано:   {self.stores_created}",
            f"Магазинов обновлено: {self.stores_updated}",
            f"Устройств создано:   {self.devices_created}",
            f"Устройств обновлено: {self.devices_updated}",
            f"Пользователей:       создано {self.users_created}, пропущено {self.users_skipped}",
        ]
        if self.merged_duplicates:
            lines.append(f"Слиты дубли кодов:   {', '.join(self.merged_duplicates)}")
        if self.sheet_only_stores:
            lines.append(
                f"Только в листе «кассы» (нужна проверка человеком): "
                f"{', '.join(self.sheet_only_stores)}"
            )
        if self.db_only_stores:
            lines.append(
                f"Только в БД, без реальных IP касс ({len(self.db_only_stores)}): "
                f"{', '.join(self.db_only_stores[:10])}"
                + (" ..." if len(self.db_only_stores) > 10 else "")
            )
        if self.needs_review:
            lines.append(
                f"Помечены «IP устарел» ({len(self.needs_review)}): "
                f"{', '.join(self.needs_review)}"
            )
        if self.conflicts:
            lines.append("")
            lines.append("КОНФЛИКТЫ (нужно подтверждение человека):")
            for c in self.conflicts:
                lines.append(
                    f"  {c.code}.{c.field}: оставлено {c.kept!r}, отброшено "
                    f"{c.dropped!r} (источник: {c.source})"
                )
        return "\n".join(lines)


def merge_duplicates(
    devices: list[LegacyDevice], *, cipher: PasswordCipher | None = None
) -> tuple[list[LegacyDevice], list[str], list[Conflict]]:
    """Слить записи с одинаковым кодом.

    Не «выбрать строку», а собрать по полям: у дубля M212 строки отличаются только
    номером симки ('nan' против '70 1729066'), и выбор строки терял бы данные.
    Шифротексты Fernet недетерминированы, поэтому пароли сравниваем расшифрованными.
    """
    grouped: dict[str, list[LegacyDevice]] = {}
    for device in devices:
        grouped.setdefault(device.code, []).append(device)

    merged: list[LegacyDevice] = []
    duplicates: list[str] = []
    conflicts: list[Conflict] = []

    for code, group in grouped.items():
        if len(group) == 1:
            merged.append(group[0])
            continue
        duplicates.append(code)
        # Приоритет — у записи с наибольшим числом заполненных полей.
        group.sort(key=lambda d: (-d.filled_count(), d.id))
        winner = group[0]
        for other in group[1:]:
            for field_name in _MERGE_FIELDS:
                mine = getattr(winner, field_name)
                theirs = getattr(other, field_name)
                if theirs is None:
                    continue
                if mine is None:
                    setattr(winner, field_name, theirs)
                elif mine != theirs:
                    conflicts.append(
                        Conflict(code, field_name, mine, theirs, "дубль в legacy-БД")
                    )
            if winner.password_encrypted is None:
                winner.password_encrypted = other.password_encrypted
            elif cipher and other.password_encrypted:
                try:
                    if cipher.decrypt(winner.password_encrypted) != cipher.decrypt(
                        other.password_encrypted
                    ):
                        conflicts.append(
                            Conflict(code, "password", "***", "***", "дубль в legacy-БД")
                        )
                except Exception:  # noqa: BLE001 — не тот ключ не должен рушить импорт
                    pass
        merged.append(winner)

    return merged, duplicates, conflicts


def _cash_by_code(records: list[CashRecord]) -> dict[str, list[CashRecord]]:
    grouped: dict[str, list[CashRecord]] = {}
    for record in records:
        grouped.setdefault(record.code, []).append(record)
    return grouped


async def import_legacy(
    session: AsyncSession,
    *,
    sqlite_path: str,
    xlsx_path: str | None = None,
    legacy_cipher: PasswordCipher | None = None,
    new_cipher: PasswordCipher | None = None,
    dry_run: bool = False,
) -> ImportReport:
    """Перенести магазины, устройства и пользователей legacy-сайта."""
    report = ImportReport()
    data = read_legacy_db(sqlite_path)

    devices, duplicates, conflicts = merge_duplicates(data.devices, cipher=legacy_cipher)
    report.merged_duplicates = duplicates
    report.conflicts.extend(conflicts)

    cash_records = _cash_by_code(read_cash_sheet(xlsx_path)) if xlsx_path else {}
    review_codes = read_review_sheet(xlsx_path) if xlsx_path else set()

    existing = {
        s.code: s for s in (await session.execute(select(Store))).scalars().all()
    }

    db_codes = {d.code for d in devices}
    sheet_codes = set(cash_records)
    report.sheet_only_stores = sorted(sheet_codes - db_codes)
    report.db_only_stores = sorted(db_codes - sheet_codes)

    # --- Магазины из legacy-БД ---
    for device in devices:
        store = existing.get(device.code)
        created = store is None
        if created:
            store = Store(code=device.code, name=device.code, region=device.region or "—")
            session.add(store)
            existing[device.code] = store
            report.stores_created += 1
        else:
            report.stores_updated += 1

        store.region = device.region or store.region or "—"
        store.mikrotik_dns = device.mikrotik_dns
        store.anydesk_id = device.anydesk_id
        store.login_mikrotik = device.login_mikrotik
        store.isp = device.isp
        store.login_internet = device.login_internet
        store.sim_number = device.sim_number
        store.lte_interface = store.lte_interface or "lte1"
        store.updated_by = device.updated_by

        # Лист «кассы» — заявленный источник адресов, поэтому шлюз берём оттуда,
        # но расхождение обязано быть видно человеку: неверный шлюз означает вход
        # в роутер чужого магазина.
        sheet_gateway = next(
            (
                r.ip_address
                for r in cash_records.get(device.code, [])
                if r.kind == "mikrotik" and r.ip_address
            ),
            None,
        )
        if sheet_gateway and device.gateway_ip and sheet_gateway != device.gateway_ip:
            report.conflicts.append(
                Conflict(
                    device.code, "gateway_ip", sheet_gateway, device.gateway_ip,
                    "лист «кассы» против legacy-БД",
                )
            )
        store.gateway_ip = sheet_gateway or device.gateway_ip

        # Пароль: читаем старым ключом, пишем новым (старый выводится из обращения).
        if device.password_encrypted:
            if legacy_cipher and new_cipher:
                try:
                    plain = legacy_cipher.decrypt(device.password_encrypted)
                    store.password_encrypted = new_cipher.encrypt(plain)
                except Exception:  # noqa: BLE001
                    report.conflicts.append(
                        Conflict(device.code, "password", None, None, "не расшифровался")
                    )
            else:
                store.password_encrypted = device.password_encrypted

    await session.flush()

    # --- Магазины, которые есть только в листе «кассы» ---
    for code in report.sheet_only_stores:
        if code in existing:
            continue
        store = Store(code=code, name=code, region="Unknown", is_active=False)
        session.add(store)
        existing[code] = store
        report.stores_created += 1
    await session.flush()

    # --- Устройства ---
    known_devices = {
        (d.store_id, d.kind): d
        for d in (await session.execute(select(StoreDevice))).scalars().all()
    }

    for code, records in cash_records.items():
        store = existing.get(code)
        if store is None:
            continue
        for record in records:
            device_row = known_devices.get((store.id, record.kind))
            if device_row is None:
                device_row = StoreDevice(store_id=store.id, kind=record.kind)
                session.add(device_row)
                known_devices[(store.id, record.kind)] = device_row
                report.devices_created += 1
            else:
                report.devices_updated += 1
            device_row.dns_name = record.dns_name
            device_row.ip_address = record.ip_address
            device_row.needs_ip_review = code in review_codes
            # Пингуем только то, у чего есть реальный адрес. У магазинов без листа
            # «кассы» DNS сгенерирован скриптом и, скорее всего, не резолвится —
            # иначе «Офлайн кассы» утонет в ложных офлайнах.
            device_row.is_ping_target = bool(record.ip_address) and record.kind != "cctv"

    # --- Магазины без листа «кассы»: только DNS, без пинга ---
    for device in devices:
        if device.code in cash_records:
            continue
        store = existing[device.code]
        for kind, dns in (
            ("mikrotik", device.mikrotik_dns),
            ("cash1", device.cash1_dns),
            ("cash2", device.cash2_dns),
        ):
            if not dns:
                continue
            device_row = known_devices.get((store.id, kind))
            if device_row is None:
                device_row = StoreDevice(store_id=store.id, kind=kind)
                session.add(device_row)
                known_devices[(store.id, kind)] = device_row
                report.devices_created += 1
            else:
                report.devices_updated += 1
            device_row.dns_name = dns
            device_row.ip_address = None
            device_row.is_ping_target = False  # адрес не подтверждён

    report.needs_review = sorted(review_codes & set(existing))

    # --- Пользователи ---
    known_users = {
        u.username for u in (await session.execute(select(User))).scalars().all()
    }
    for legacy_user in data.users:
        if legacy_user.username in known_users:
            report.users_skipped += 1
            continue
        session.add(
            User(
                username=legacy_user.username,
                full_name=legacy_user.full_name,
                # Хэш Werkzeug scrypt: bcrypt его не проверит, поэтому
                # verify_password умеет обе схемы и пересчитает при первом входе.
                password_hash=legacy_user.password_hash,
                role=legacy_user.role,
                # Учётка `test` с ролью admin не из сидов — заводим неактивной,
                # но сохраняем, чтобы не терять след.
                is_active=legacy_user.active and legacy_user.username != "test",
                created_at=now_utc(),
            )
        )
        report.users_created += 1

    if dry_run:
        await session.rollback()
    else:
        await session.commit()
    return report
