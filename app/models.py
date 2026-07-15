"""ORM-модели единого сайта: магазины, их устройства, баланс, ping, юзеры, аудит."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def now_utc() -> datetime:
    return datetime.now(UTC)


# --- Значения-справочники (хранятся строками для переносимости SQLite/PG) ---
# unsupported = оператор симки не поддерживает наш способ снятия остатка.
# Это НЕ "нет данных": такой магазин не алертит и честно помечен в интерфейсе.
BALANCE_STATUSES = ("ok", "low", "zero", "unknown", "unsupported")
# Роли портированы из legacy-сайта один в один. Плоский список без иерархии.
USER_ROLES = ("admin", "engineer", "line1")
ALERT_SEVERITIES = ("low", "zero")
# Типы устройств магазина (источник — лист «кассы» Excel-инвентаря).
DEVICE_KINDS = ("mikrotik", "cash1", "cash2", "cctv")
BALANCE_SOURCES = ("ussd", "manual")

# Поля, которые роль line1 имеет право менять. Ограничение серверное:
# в legacy-сайте disabled-инпуты были косметикой, а границей была эта проверка.
LINE1_EDITABLE_FIELDS = ("anydesk_id", "isp", "login_internet", "sim_number")


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Код магазина (M101, Dz1...). Канонично в верхнем регистре: legacy-источники
    # писали его в разном регистре (Dz1 в БД vs DZ1 в листе «кассы»).
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255))
    region: Mapped[str] = mapped_column(String(64), index=True)

    gateway_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    mikrotik_dns: Mapped[str | None] = mapped_column(String(128), nullable=True)
    anydesk_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Креды роутера магазина: хранятся для людей (их вводят руками в WinBox).
    # Интеграция баланса ими НИКОГДА не пользуется — у неё общий сервисный кред.
    login_mikrotik: Mapped[str | None] = mapped_column(String(64), nullable=True)
    password_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    isp: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    login_internet: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sim_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lte_interface: Mapped[str | None] = mapped_column(String(32), default="lte1")

    # Оператор симки — спрашивается у самого роутера (/interface lte monitor).
    # Колонка isp описывает ПРОВОДНОЙ канал и оператора симки не предсказывает.
    sim_operator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sim_imsi: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # Ручное переопределение провайдера баланса (напр. проводной Comnet + SIM Uzmobile).
    balance_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, onupdate=now_utc
    )
    updated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)

    devices: Mapped[list[StoreDevice]] = relationship(
        back_populates="store", cascade="all, delete-orphan"
    )
    snapshots: Mapped[list[BalanceSnapshot]] = relationship(
        back_populates="store", cascade="all, delete-orphan"
    )
    alerts: Mapped[list[Alert]] = relationship(
        back_populates="store", cascade="all, delete-orphan"
    )


class StoreDevice(Base):
    """Устройство магазина: микротик, касса 1/2, CCTV. Источник — лист «кассы»."""

    __tablename__ = "store_devices"
    __table_args__ = (UniqueConstraint("store_id", "kind", name="uq_store_device_kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    dns_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    # Пингуем только то, у чего есть проверенный адрес. У 53 магазинов DNS-имена
    # сгенерированы скриптом и, скорее всего, не резолвятся — иначе «Офлайн кассы»
    # утонет в ложных офлайнах в первый же день.
    is_ping_target: Mapped[bool] = mapped_column(Boolean, default=False)
    # Человек пометил IP как устаревший (лист «Надо менять IP на кассах»).
    needs_ip_review: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc
    )

    store: Mapped[Store] = relationship(back_populates="devices")
    ping_status: Mapped[PingStatus | None] = relationship(
        back_populates="device", cascade="all, delete-orphan", uselist=False
    )


class PingStatus(Base):
    """Текущее состояние пинга устройства. Только «сейчас», истории не копим."""

    __tablename__ = "ping_statuses"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(
        ForeignKey("store_devices.id"), unique=True, index=True
    )
    online: Mapped[bool] = mapped_column(Boolean, default=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    # «Офлайн с 14:32» — людям нужно это, а не «когда мы последний раз смотрели».
    last_online_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    device: Mapped[StoreDevice] = relationship(back_populates="ping_status")


class BalanceSnapshot(Base):
    """Снимок остатка интернета. Хранится вечно — на нём строится аналитика."""

    __tablename__ = "balance_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), index=True)
    balance: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(8), nullable=True)  # MB/GB
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    source: Mapped[str] = mapped_column(String(16), default="ussd")
    raw: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, index=True
    )

    store: Mapped[Store] = relationship(back_populates="snapshots")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="balance")
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    acknowledged_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )

    store: Mapped[Store] = relationship(back_populates="alerts")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # bcrypt для новых, legacy scrypt:32768:8:1$... до первого входа — хэши
    # самоописательны по префиксу, отдельная колонка с алгоритмом не нужна.
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default="line1")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Кто завёл этого пользователя (в legacy-сайте не отслеживалось вообще).
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_by: Mapped[User | None] = relationship(remote_side=[id])


class AuditLog(Base):
    """Журнал действий: кто кого создал, кто раскрывал пароли, кто что менял."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now_utc, index=True
    )
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # Денормализовано намеренно: запись должна пережить удаление пользователя.
    actor_username: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), index=True)
    object_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    object_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    object_label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Изменённые поля и т.п. Секретов здесь быть не должно никогда.
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
