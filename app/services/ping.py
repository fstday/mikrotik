"""Ping-мониторинг устройств магазинов (шлюз, кассы, CCTV).

Портировано из legacy-сайта, но на asyncio: там был демон-поток с ThreadPoolExecutor
внутри веб-процесса и кэшем в памяти (статусы терялись при рестарте, а каждый воркер
gunicorn пинговал флот независимо). У нас — job планировщика и статусы в БД.

Пингуем ТОЛЬКО устройства с is_ping_target: у 53 магазинов DNS-имена сгенерированы
скриптом и, скорее всего, не резолвятся — иначе «Офлайн кассы» с первого дня утонет
в ложных офлайнах и доверие к странице будет потеряно.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.config import Settings
from app.models import PingStatus, StoreDevice, now_utc


@dataclass
class ProbeResult:
    online: bool
    latency_ms: float | None = None


class Prober:
    """Интерфейс проверки доступности.

    Отдельный класс не ради абстракции: в образе python:3.12-slim бинарника ping нет
    вовсе, а ICMP из контейнера требует CAP_NET_RAW или ping_group_range. Если это
    окажется неудобно — подменяется на TcpProber без правки монитора.
    """

    async def probe(self, target: str, timeout: float) -> ProbeResult:
        raise NotImplementedError


class IcmpProber(Prober):
    async def probe(self, target: str, timeout: float) -> ProbeResult:
        started = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                "ping",
                "-c",
                "1",
                "-W",
                str(int(max(timeout, 1))),
                target,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            code = await asyncio.wait_for(proc.wait(), timeout=timeout + 2)
        except (TimeoutError, asyncio.TimeoutError):
            return ProbeResult(online=False)
        except (FileNotFoundError, OSError):
            # Бинарника ping нет — это ошибка окружения, а не офлайн устройства.
            return ProbeResult(online=False)
        latency = (time.monotonic() - started) * 1000
        return ProbeResult(online=code == 0, latency_ms=round(latency, 1) if code == 0 else None)


class TcpProber(Prober):
    """Запасной пробер: TCP-connect. Не требует ни бинарника, ни capability."""

    def __init__(self, port: int = 80) -> None:
        self._port = port

    async def probe(self, target: str, timeout: float) -> ProbeResult:
        started = time.monotonic()
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(target, self._port), timeout=timeout
            )
            writer.close()
            await writer.wait_closed()
        except (OSError, TimeoutError, asyncio.TimeoutError):
            return ProbeResult(online=False)
        return ProbeResult(online=True, latency_ms=round((time.monotonic() - started) * 1000, 1))


def target_of(device: StoreDevice) -> str | None:
    """Что пинговать: IP надёжнее сгенерированного DNS-имени."""
    return device.ip_address or device.dns_name


async def ping_targets(session: AsyncSession) -> list[StoreDevice]:
    return list(
        (
            await session.execute(
                select(StoreDevice)
                .options(selectinload(StoreDevice.ping_status))
                .where(StoreDevice.is_ping_target.is_(True))
            )
        )
        .scalars()
        .all()
    )


def apply_result(status: PingStatus, result: ProbeResult) -> PingStatus:
    """Обновить статус устройства по результату пробы."""
    status.online = result.online
    status.latency_ms = result.latency_ms
    status.checked_at = now_utc()
    if result.online:
        status.consecutive_failures = 0
        # «Офлайн с 14:32» считается именно отсюда.
        status.last_online_at = status.checked_at
    else:
        status.consecutive_failures = (status.consecutive_failures or 0) + 1
    return status


async def run_ping_sweep(
    session: AsyncSession, *, settings: Settings, prober: Prober | None = None
) -> dict:
    """Обойти все ping-цели и записать статусы."""
    prober = prober or IcmpProber()
    devices = await ping_targets(session)
    semaphore = asyncio.Semaphore(settings.ping_max_concurrency)
    online = offline = 0

    async def check(device: StoreDevice) -> tuple[StoreDevice, ProbeResult]:
        target = target_of(device)
        if not target:
            return device, ProbeResult(online=False)
        async with semaphore:
            return device, await prober.probe(target, settings.ping_timeout_seconds)

    for coro in asyncio.as_completed([check(d) for d in devices]):
        device, result = await coro
        status = device.ping_status
        if status is None:
            status = PingStatus(device_id=device.id)
            session.add(status)
        apply_result(status, result)
        if result.online:
            online += 1
        else:
            offline += 1

    await session.commit()
    return {"checked": len(devices), "online": online, "offline": offline}


async def ping_job(session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> dict:
    async with session_factory() as session:
        return await run_ping_sweep(session, settings=settings)
