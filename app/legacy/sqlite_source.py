"""Чтение legacy-базы inventory.db напрямую через sqlite3.

Flask-модели старого сайта не импортируем: он выключается, тянуть его зависимости
в наш процесс незачем.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from app.legacy.cleaning import clean_float_like, clean_str, normalize_code


@dataclass
class LegacyDevice:
    id: int
    code: str
    region: str | None
    gateway_ip: str | None = None
    mikrotik_dns: str | None = None
    anydesk_id: str | None = None
    login_mikrotik: str | None = None
    password_encrypted: bytes | None = None
    isp: str | None = None
    login_internet: str | None = None
    sim_number: str | None = None
    cash1_dns: str | None = None
    cash2_dns: str | None = None
    updated_by: str | None = None

    def filled_count(self) -> int:
        """Сколько содержательных полей заполнено — для слияния дублей."""
        fields = (
            self.gateway_ip, self.mikrotik_dns, self.anydesk_id, self.login_mikrotik,
            self.isp, self.login_internet, self.sim_number,
        )
        return sum(1 for f in fields if f)


@dataclass
class LegacyUser:
    id: int
    username: str
    full_name: str | None
    password_hash: str
    role: str
    active: bool


@dataclass
class LegacyData:
    devices: list[LegacyDevice] = field(default_factory=list)
    users: list[LegacyUser] = field(default_factory=list)


def _open_readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def read_legacy_db(path: str | Path) -> LegacyData:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Не найдена legacy-база: {path}")

    data = LegacyData()
    conn = _open_readonly(path)
    try:
        for row in conn.execute("SELECT * FROM device"):
            code = normalize_code(row["shop"])
            if not code:
                continue
            data.devices.append(
                LegacyDevice(
                    id=row["id"],
                    code=code,
                    region=clean_str(row["region"]),
                    gateway_ip=clean_str(row["gateway_ip"]),
                    mikrotik_dns=clean_str(row["mikrotik_dns"]),
                    anydesk_id=clean_float_like(row["anydesk_id"]),
                    login_mikrotik=clean_str(row["login_mikrotik"]),
                    password_encrypted=row["password_encrypted"],
                    isp=clean_str(row["isp"]),
                    login_internet=clean_str(row["login_internet"]),
                    sim_number=clean_str(row["simcard"]),
                    cash1_dns=clean_str(row["cash1_ip"]),  # колонка *_ip, а внутри DNS
                    cash2_dns=clean_str(row["cash2_ip"]),
                    updated_by=clean_str(row["updated_by"]),
                )
            )
        for row in conn.execute("SELECT * FROM user"):
            data.users.append(
                LegacyUser(
                    id=row["id"],
                    username=str(row["username"]).strip(),
                    full_name=clean_str(row["full_name"]),
                    password_hash=row["password_hash"],
                    role=str(row["role"]).strip(),
                    active=bool(row["active"]),
                )
            )
    finally:
        conn.close()
    return data
