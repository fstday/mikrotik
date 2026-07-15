"""Импорт legacy-данных: очистка, дубли, джойн с листом «кассы», идемпотентность.

Фикстуры генерируются прямо здесь: бинарников в git нет, секретов нет, реальный
inventory.db (405 паролей роутеров) в тестах не участвует.
"""
from __future__ import annotations

import sqlite3

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.crypto import PasswordCipher
from app.legacy.cleaning import clean_float_like, clean_str, normalize_code
from app.legacy.excel_source import read_cash_sheet, read_review_sheet
from app.legacy.importer import import_legacy, merge_duplicates
from app.legacy.sqlite_source import LegacyDevice, read_legacy_db
from app.models import Store, StoreDevice, User
from tests.conftest import TEST_FERNET_KEY

LEGACY_KEY = "hxLDmUqvXpVDFZ1nT4KMDIiVUZ0z7Lt5wqcXQyGWvSg="

DEVICE_DDL = """
CREATE TABLE device (
    id INTEGER NOT NULL PRIMARY KEY,
    region VARCHAR(64) NOT NULL, shop VARCHAR(64) NOT NULL,
    gateway_ip VARCHAR(64), mikrotik_dns VARCHAR(128), anydesk_id VARCHAR(64),
    login_mikrotik VARCHAR(64), password_encrypted BLOB, isp VARCHAR(64),
    login_internet VARCHAR(64), simcard VARCHAR(64), router VARCHAR(64),
    updated_by VARCHAR(64), updated_at DATETIME, cash1_ip VARCHAR(64),
    cash2_ip VARCHAR(64), internet_balance_mb INTEGER, balance_checked_at VARCHAR(64)
)
"""
USER_DDL = """
CREATE TABLE user (
    id INTEGER NOT NULL PRIMARY KEY, username VARCHAR(64) NOT NULL UNIQUE,
    full_name VARCHAR(128), password_hash VARCHAR(256) NOT NULL,
    role VARCHAR(20) NOT NULL, active BOOLEAN
)
"""


@pytest.fixture
def legacy_cipher() -> PasswordCipher:
    return PasswordCipher(LEGACY_KEY)


@pytest.fixture
def legacy_db(tmp_path, legacy_cipher):
    """Legacy-подобная SQLite со всеми граблями оригинала."""
    path = tmp_path / "inventory.db"
    conn = sqlite3.connect(path)
    conn.execute(DEVICE_DDL)
    conn.execute(USER_DDL)

    def device(id, shop, region, **kw):
        row = {
            "gateway_ip": "10.1.5.1", "mikrotik_dns": f"mikrot.{shop.lower()}.xrnet.dc",
            "anydesk_id": "1478373011", "login_mikrotik": "admin",
            "password_encrypted": legacy_cipher.encrypt(f"pw-{shop}"),
            "isp": "Uztelecom", "login_internet": "b00005704406",
            "simcard": "77 0760118", "router": "Mikrotik", "updated_by": "import",
            "updated_at": "2026-07-14 07:17:13", "cash1_ip": f"cash1.{shop.lower()}.xrnet.dc",
            "cash2_ip": f"cash2.{shop.lower()}.xrnet.dc",
        }
        row.update(kw)
        conn.execute(
            "INSERT INTO device (id, shop, region, gateway_ip, mikrotik_dns, anydesk_id,"
            " login_mikrotik, password_encrypted, isp, login_internet, simcard, router,"
            " updated_by, updated_at, cash1_ip, cash2_ip)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (id, shop, region, row["gateway_ip"], row["mikrotik_dns"], row["anydesk_id"],
             row["login_mikrotik"], row["password_encrypted"], row["isp"],
             row["login_internet"], row["simcard"], row["router"], row["updated_by"],
             row["updated_at"], row["cash1_ip"], row["cash2_ip"]),
        )

    # Шлюзы совпадают с листом «кассы» — как у подавляющего большинства магазинов.
    device(1, "M101", "Toshkent", gateway_ip="10.1.5.1")
    # Мусор pandas: пустые ячейки приехали строкой 'nan'.
    device(2, "M102", "Toshkent", gateway_ip="10.1.8.1", isp="nan", login_internet="nan",
           simcard="nan", anydesk_id="nan")
    # Дубль M212: строки отличаются только симкой (реальный случай).
    device(3, "M212", "Toshkent", gateway_ip="10.1.9.1", simcard="nan")
    device(4, "M212", "Toshkent", gateway_ip="10.1.9.1", simcard="70 1729066")
    # Регистр кода: в БД Dz1, в листе «кассы» DZ1.
    device(5, "Dz1", "Jizzax", gateway_ip="10.2.1.1")
    # Единственный конфликт шлюза: в листе 10.4.69.1, в БД — другой адрес.
    device(6, "M11", "Toshkent", gateway_ip="10.5.45.1")
    # Магазин без листа «кассы» — DNS выдуман скриптом, пинговать нельзя.
    device(7, "Bh1", "Bukhara", gateway_ip="10.9.1.1")

    users = [
        (1, "admin1", "Администратор", "scrypt:32768:8:1$salt$abc", "admin", 1),
        (2, "line1", "Первая линия", "scrypt:32768:8:1$salt$def", "line1", 1),
        (3, "test", "test", "scrypt:32768:8:1$salt$xyz", "admin", 1),
    ]
    conn.executemany("INSERT INTO user VALUES (?,?,?,?,?,?)", users)
    conn.commit()
    conn.close()
    return str(path)


@pytest.fixture
def legacy_xlsx(tmp_path):
    """Excel с листом «кассы»: баннер в строке 1, шапка в строке 2, forward-fill кода."""
    path = tmp_path / "inventory.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "кассы"
    sheet.append(["Xalq Retail — DNS Records (xrnet.dc)"])  # баннер
    sheet.append(["Магазин", "Устройство", "DNS Имя", "IP Адрес", "Зона"])

    def block(code, base):
        # Код только в первой строке четвёрки — дальше пусто.
        sheet.append([code, "Касса 1", f"cash1.{code.lower()}.xrnet.dc", f"{base}.4", "xrnet.dc"])
        sheet.append(["", "Касса 2", f"cash2.{code.lower()}.xrnet.dc", f"{base}.5", "xrnet.dc"])
        sheet.append(["", "MikroTik", f"mikrot.{code.lower()}.xrnet.dc", f"{base}.1", "xrnet.dc"])
        sheet.append(["", "CCTV", f"cctv.{code.lower()}.xrnet.dc", f"{base}.10", "xrnet.dc"])

    block("M101", "10.1.5")
    block("M102", "10.1.8")
    block("M212", "10.1.9")
    block("DZ1", "10.2.1")  # регистр отличается от БД (Dz1)
    block("M11", "10.4.69")  # конфликт: в БД 10.5.45.1
    block("M70", "10.7.7")  # магазина нет в БД

    review = workbook.create_sheet("Надо менять IP на кассах")
    review.append(["Store", "Cash_1", "Cash_2"])
    review.append(["M101", "+", "+"])

    workbook.save(path)
    return str(path)


class TestCleaning:
    @pytest.mark.parametrize(
        "raw,expected",
        [("nan", None), ("NaN", None), ("", None), ("  ", None), ("-", None),
         ("Uztelecom", "Uztelecom"), ("  M101  ", "M101"), (None, None)],
    )
    def test_clean_str(self, raw, expected):
        assert clean_str(raw) == expected

    @pytest.mark.parametrize(
        "raw,expected", [("m101", "M101"), (" Dz1 ", "DZ1"), ("nan", None), (None, None)]
    )
    def test_normalize_code(self, raw, expected):
        assert normalize_code(raw) == expected

    @pytest.mark.parametrize(
        "raw,expected",
        [("1478373011.0", "1478373011"), ("770760118", "770760118"),
         ("77 0760118", "77 0760118"), ("nan", None)],
    )
    def test_clean_float_like(self, raw, expected):
        """Excel отдавал AnyDesk ID и симки как float в научной нотации."""
        assert clean_float_like(raw) == expected


class TestSqliteSource:
    def test_reads_devices_and_cleans_nan(self, legacy_db):
        data = read_legacy_db(legacy_db)
        m102 = next(d for d in data.devices if d.code == "M102")
        assert m102.isp is None
        assert m102.sim_number is None
        assert m102.anydesk_id is None

    def test_uppercases_codes(self, legacy_db):
        codes = {d.code for d in read_legacy_db(legacy_db).devices}
        assert "DZ1" in codes and "Dz1" not in codes

    def test_reads_users(self, legacy_db):
        assert {u.username for u in read_legacy_db(legacy_db).users} == {
            "admin1", "line1", "test"
        }

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            read_legacy_db(tmp_path / "нет.db")


class TestExcelSource:
    def test_forward_fills_store_code(self, legacy_xlsx):
        records = read_cash_sheet(legacy_xlsx)
        m101 = [r for r in records if r.code == "M101"]
        assert len(m101) == 4  # код был только в первой строке блока

    def test_maps_device_kinds(self, legacy_xlsx):
        records = read_cash_sheet(legacy_xlsx)
        assert {r.kind for r in records if r.code == "M101"} == {
            "cash1", "cash2", "mikrotik", "cctv"
        }

    def test_reads_real_ips(self, legacy_xlsx):
        records = read_cash_sheet(legacy_xlsx)
        cash1 = next(r for r in records if r.code == "M101" and r.kind == "cash1")
        assert cash1.ip_address == "10.1.5.4"

    def test_review_sheet(self, legacy_xlsx):
        assert read_review_sheet(legacy_xlsx) == {"M101"}

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            read_cash_sheet(tmp_path / "нет.xlsx")

    def test_missing_review_sheet_is_empty(self, tmp_path):
        assert read_review_sheet(tmp_path / "нет.xlsx") == set()


class TestMergeDuplicates:
    def test_merges_field_wise_not_by_picking_row(self):
        """У дубля M212 строки отличаются только симкой — выбор строки терял бы данные."""
        devices = [
            LegacyDevice(id=1, code="M212", region="Toshkent", sim_number=None,
                         isp="Uztelecom"),
            LegacyDevice(id=2, code="M212", region="Toshkent", sim_number="70 1729066",
                         isp=None),
        ]
        merged, duplicates, _ = merge_duplicates(devices)
        assert len(merged) == 1
        assert duplicates == ["M212"]
        assert merged[0].sim_number == "70 1729066"
        assert merged[0].isp == "Uztelecom"

    def test_reports_conflicting_values(self):
        devices = [
            LegacyDevice(id=1, code="X1", region="A", isp="Comnet"),
            LegacyDevice(id=2, code="X1", region="A", isp="Sarkor"),
        ]
        _, _, conflicts = merge_duplicates(devices)
        assert len(conflicts) == 1
        assert conflicts[0].field == "isp"

    def test_no_duplicates_passes_through(self):
        devices = [LegacyDevice(id=1, code="A", region="R")]
        merged, duplicates, conflicts = merge_duplicates(devices)
        assert len(merged) == 1 and duplicates == [] and conflicts == []

    def test_different_passwords_compared_decrypted(self, legacy_cipher):
        """Fernet недетерминирован: сравнивать шифротексты бессмысленно."""
        devices = [
            LegacyDevice(id=1, code="X1", region="A",
                         password_encrypted=legacy_cipher.encrypt("одинаковый")),
            LegacyDevice(id=2, code="X1", region="A",
                         password_encrypted=legacy_cipher.encrypt("одинаковый")),
        ]
        _, _, conflicts = merge_duplicates(devices, cipher=legacy_cipher)
        assert [c for c in conflicts if c.field == "password"] == []

    def test_password_conflict_detected(self, legacy_cipher):
        devices = [
            LegacyDevice(id=1, code="X1", region="A",
                         password_encrypted=legacy_cipher.encrypt("первый")),
            LegacyDevice(id=2, code="X1", region="A",
                         password_encrypted=legacy_cipher.encrypt("второй")),
        ]
        _, _, conflicts = merge_duplicates(devices, cipher=legacy_cipher)
        assert any(c.field == "password" for c in conflicts)


class TestImport:
    async def _run(self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher, **kw):
        return await import_legacy(
            db_session,
            sqlite_path=legacy_db,
            xlsx_path=legacy_xlsx,
            legacy_cipher=legacy_cipher,
            new_cipher=cipher,
            **kw,
        )

    async def test_creates_stores(self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        codes = {
            s.code for s in (await db_session.execute(select(Store))).scalars().all()
        }
        # 6 уникальных из БД (M212 слит) + M70 только из листа
        assert codes == {"M101", "M102", "M212", "DZ1", "M11", "BH1", "M70"}
        assert report.stores_created == 7

    async def test_merges_m212(self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        assert report.merged_duplicates == ["M212"]
        store = (
            await db_session.execute(select(Store).where(Store.code == "M212"))
        ).scalar_one()
        assert store.sim_number == "70 1729066"  # непустое значение победило

    async def test_case_insensitive_join_with_sheet(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        """В БД Dz1, в листе DZ1 — наивный джойн потерял бы этот магазин."""
        await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        store = (
            await db_session.execute(select(Store).where(Store.code == "DZ1"))
        ).scalar_one()
        devices = (
            await db_session.execute(
                select(StoreDevice).where(StoreDevice.store_id == store.id)
            )
        ).scalars().all()
        assert {d.kind for d in devices} == {"cash1", "cash2", "mikrotik", "cctv"}
        assert next(d for d in devices if d.kind == "cash1").ip_address == "10.2.1.4"

    async def test_gateway_conflict_reported_loudly(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        """Неверный шлюз = вход в роутер чужого магазина. Человек обязан увидеть."""
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        gateway_conflicts = [c for c in report.conflicts if c.field == "gateway_ip"]
        assert len(gateway_conflicts) == 1
        conflict = gateway_conflicts[0]
        assert conflict.code == "M11"
        assert conflict.kept == "10.4.69.1"  # лист — заявленный источник адресов
        assert conflict.dropped == "10.5.45.1"
        assert "M11" in report.as_text()

    async def test_matching_gateways_are_not_conflicts(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        assert not [c for c in report.conflicts if c.code in ("M101", "M102", "DZ1")]

    async def test_nan_becomes_null(self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher):
        await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        store = (
            await db_session.execute(select(Store).where(Store.code == "M102"))
        ).scalar_one()
        assert store.isp is None
        assert store.sim_number is None

    async def test_password_rekeyed_to_new_cipher(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        """Старый ключ лежал в одной папке с базой — наследовать его не будем."""
        await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        store = (
            await db_session.execute(select(Store).where(Store.code == "M101"))
        ).scalar_one()
        assert cipher.decrypt(store.password_encrypted) == "pw-M101"

    async def test_only_real_ips_are_ping_targets(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        """Магазин без листа «кассы» имеет выдуманный DNS — пинговать его нельзя."""
        await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        store = (
            await db_session.execute(select(Store).where(Store.code == "BH1"))
        ).scalar_one()
        devices = (
            await db_session.execute(
                select(StoreDevice).where(StoreDevice.store_id == store.id)
            )
        ).scalars().all()
        assert devices  # DNS сохранили
        assert all(d.is_ping_target is False for d in devices)
        assert all(d.ip_address is None for d in devices)

    async def test_cctv_not_ping_target(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        cctv = (
            await db_session.execute(
                select(StoreDevice).where(StoreDevice.kind == "cctv")
            )
        ).scalars().first()
        assert cctv.is_ping_target is False

    async def test_review_flag_set(self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        assert report.needs_review == ["M101"]
        store = (
            await db_session.execute(select(Store).where(Store.code == "M101"))
        ).scalar_one()
        devices = (
            await db_session.execute(
                select(StoreDevice).where(StoreDevice.store_id == store.id)
            )
        ).scalars().all()
        assert all(d.needs_ip_review for d in devices)

    async def test_sheet_only_store_flagged_for_human(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        assert report.sheet_only_stores == ["M70"]
        store = (
            await db_session.execute(select(Store).where(Store.code == "M70"))
        ).scalar_one()
        assert store.region == "Unknown"
        assert store.is_active is False  # пока человек не подтвердит

    async def test_db_only_stores_listed(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        assert report.db_only_stores == ["BH1"]

    async def test_imports_users_with_legacy_hashes(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        assert report.users_created == 3
        user = (
            await db_session.execute(select(User).where(User.username == "admin1"))
        ).scalar_one()
        assert user.password_hash.startswith("scrypt:")  # пересчитается при входе
        assert user.role == "admin"

    async def test_test_user_imported_inactive(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        """Активная админская учётка с именем `test` не должна пережить переезд."""
        await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        user = (
            await db_session.execute(select(User).where(User.username == "test"))
        ).scalar_one()
        assert user.is_active is False

    async def test_idempotent(self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher):
        """Второй прогон не должен создать ни одной новой строки."""
        first = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        second = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)

        assert second.stores_created == 0
        assert second.devices_created == 0
        assert second.users_created == 0
        assert second.users_skipped == 3
        assert second.stores_updated == first.stores_created - len(first.sheet_only_stores)

        stores = (await db_session.execute(select(Store))).scalars().all()
        assert len(stores) == 7

    async def test_dry_run_writes_nothing(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        report = await self._run(
            db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher, dry_run=True
        )
        assert report.stores_created == 7  # отчёт посчитан
        assert (await db_session.execute(select(Store))).first() is None  # но не записан

    async def test_works_without_xlsx(self, db_session, legacy_db, legacy_cipher, cipher):
        report = await import_legacy(
            db_session,
            sqlite_path=legacy_db,
            xlsx_path=None,
            legacy_cipher=legacy_cipher,
            new_cipher=cipher,
        )
        assert report.stores_created == 6  # без M70 из листа
        assert report.devices_created > 0  # DNS из legacy-колонок

    async def test_report_text_readable(
        self, db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher
    ):
        report = await self._run(db_session, legacy_db, legacy_xlsx, legacy_cipher, cipher)
        text = report.as_text()
        assert "Магазинов создано:   7" in text
        assert "КОНФЛИКТЫ" in text
