"""Ping-мониторинг: цели, статусы, «офлайн с», защита от ложных офлайнов."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import PingStatus, StoreDevice
from app.services.ping import (
    IcmpProber,
    ProbeResult,
    Prober,
    TcpProber,
    apply_result,
    ping_targets,
    run_ping_sweep,
    target_of,
)


class FakeProber(Prober):
    def __init__(self, online_targets: set[str] | None = None):
        self._online = online_targets if online_targets is not None else set()
        self.probed: list[str] = []

    async def probe(self, target: str, timeout: float) -> ProbeResult:
        self.probed.append(target)
        online = target in self._online
        return ProbeResult(online=online, latency_ms=5.0 if online else None)


class TestTargets:
    async def test_only_ping_targets_selected(self, db_session, store_with_devices):
        """CCTV помечен is_ping_target=False — его не трогаем."""
        targets = await ping_targets(db_session)
        assert {d.kind for d in targets} == {"mikrotik", "cash1", "cash2"}

    async def test_prefers_ip_over_generated_dns(self, store_with_devices):
        device = StoreDevice(
            kind="cash1", dns_name="cash1.m16.xrnet.dc", ip_address="10.1.0.4"
        )
        assert target_of(device) == "10.1.0.4"

    async def test_falls_back_to_dns(self):
        device = StoreDevice(kind="cash1", dns_name="cash1.m16.xrnet.dc")
        assert target_of(device) == "cash1.m16.xrnet.dc"

    async def test_no_target_at_all(self):
        assert target_of(StoreDevice(kind="cash1")) is None


class TestApplyResult:
    def test_online_resets_failures_and_stamps_last_online(self):
        status = PingStatus(device_id=1, consecutive_failures=5)
        apply_result(status, ProbeResult(online=True, latency_ms=12.5))
        assert status.online is True
        assert status.consecutive_failures == 0
        assert status.last_online_at == status.checked_at
        assert status.latency_ms == 12.5

    def test_offline_increments_failures_and_keeps_last_online(self):
        earlier = datetime(2026, 7, 15, 10, 0, tzinfo=UTC)
        status = PingStatus(
            device_id=1, consecutive_failures=2, last_online_at=earlier, online=True
        )
        apply_result(status, ProbeResult(online=False))
        assert status.online is False
        assert status.consecutive_failures == 3
        # «Офлайн с» обязан остаться прежним — это и есть ценность страницы.
        assert status.last_online_at == earlier

    def test_offline_from_scratch(self):
        status = PingStatus(device_id=1)
        apply_result(status, ProbeResult(online=False))
        assert status.consecutive_failures == 1
        assert status.last_online_at is None


class TestSweep:
    async def test_creates_statuses(self, db_session, store_with_devices, settings):
        prober = FakeProber({"10.1.0.1", "10.1.0.4"})
        result = await run_ping_sweep(db_session, settings=settings, prober=prober)
        assert result == {"checked": 3, "online": 2, "offline": 1}
        assert len((await db_session.execute(select(PingStatus))).scalars().all()) == 3

    async def test_cctv_not_probed(self, db_session, store_with_devices, settings):
        prober = FakeProber()
        await run_ping_sweep(db_session, settings=settings, prober=prober)
        assert "10.1.1.10" not in prober.probed

    async def test_second_sweep_updates_not_duplicates(
        self, db_session, store_with_devices, settings
    ):
        await run_ping_sweep(db_session, settings=settings, prober=FakeProber({"10.1.0.1"}))
        await run_ping_sweep(db_session, settings=settings, prober=FakeProber())
        statuses = (await db_session.execute(select(PingStatus))).scalars().all()
        assert len(statuses) == 3
        assert all(s.online is False for s in statuses)

    async def test_device_without_target_counted_offline(
        self, db_session, store, settings
    ):
        db_session.add(
            StoreDevice(store_id=store.id, kind="cash1", is_ping_target=True)
        )
        await db_session.commit()
        result = await run_ping_sweep(db_session, settings=settings, prober=FakeProber())
        assert result["offline"] == 1

    async def test_empty_fleet(self, db_session, settings):
        assert await run_ping_sweep(db_session, settings=settings, prober=FakeProber()) == {
            "checked": 0,
            "online": 0,
            "offline": 0,
        }


class TestProbers:
    async def test_icmp_missing_binary_is_offline_not_crash(self, monkeypatch, settings):
        """В python:3.12-slim бинарника ping нет — не должно ронять монитор."""

        async def no_binary(*args, **kwargs):
            raise FileNotFoundError("ping not found")

        monkeypatch.setattr("asyncio.create_subprocess_exec", no_binary)
        result = await IcmpProber().probe("10.0.0.1", 1.0)
        assert result.online is False

    async def test_tcp_prober_offline_on_refused(self):
        # Порт 1 на localhost закрыт — connect обязан аккуратно вернуть offline.
        result = await TcpProber(port=1).probe("127.0.0.1", 0.2)
        assert result.online is False
