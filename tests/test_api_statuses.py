"""Статусы пинга, «Офлайн кассы», алерты и аналитика."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.models import Alert, BalanceSnapshot, PingStatus, Store, StoreDevice


async def _set_status(db_session, store, kind, *, online, last_online_at=None):
    from sqlalchemy import select

    device = (
        await db_session.execute(
            select(StoreDevice).where(
                StoreDevice.store_id == store.id, StoreDevice.kind == kind
            )
        )
    ).scalar_one()
    db_session.add(
        PingStatus(
            device_id=device.id,
            online=online,
            last_online_at=last_online_at,
            consecutive_failures=0 if online else 3,
        )
    )
    await db_session.commit()


class TestStatuses:
    async def test_lists_ping_targets(self, client, login_as, store_with_devices):
        await login_as("line1")
        data = (await client.get("/api/statuses")).json()
        assert len(data["statuses"]) == 3  # cctv не ping-цель

    async def test_etag_returns_304(self, client, login_as, store_with_devices):
        """Страницу опрашивают каждые 5с, данные меняются раз в минуту."""
        await login_as("line1")
        first = await client.get("/api/statuses")
        etag = first.headers["ETag"]
        second = await client.get("/api/statuses", headers={"If-None-Match": etag})
        assert second.status_code == 304

    async def test_etag_changes_when_data_changes(
        self, client, login_as, store_with_devices, db_session
    ):
        await login_as("line1")
        etag = (await client.get("/api/statuses")).headers["ETag"]
        await _set_status(db_session, store_with_devices, "cash1", online=False)
        assert (await client.get("/api/statuses")).headers["ETag"] != etag


class TestOfflineCash:
    async def test_lists_only_offline_cash(
        self, client, login_as, store_with_devices, db_session
    ):
        await _set_status(db_session, store_with_devices, "cash1", online=False)
        await _set_status(db_session, store_with_devices, "cash2", online=True)
        await _set_status(db_session, store_with_devices, "mikrotik", online=False)

        await login_as("line1")
        data = (await client.get("/api/statuses/offline-cash")).json()
        assert [i["kind"] for i in data["offline"]] == ["cash1"]

    async def test_reports_since_when_offline(
        self, client, login_as, store_with_devices, db_session
    ):
        """Людям нужно «офлайн с 14:32», а не «когда мы смотрели»."""
        since = datetime(2026, 7, 15, 9, 32, tzinfo=UTC)
        await _set_status(
            db_session, store_with_devices, "cash1", online=False, last_online_at=since
        )
        await login_as("line1")
        data = (await client.get("/api/statuses/offline-cash")).json()
        assert data["offline"][0]["last_online_at"].startswith("2026-07-15T09:32")
        assert data["offline"][0]["consecutive_failures"] == 3

    async def test_all_online_gives_empty(
        self, client, login_as, store_with_devices, db_session
    ):
        await _set_status(db_session, store_with_devices, "cash1", online=True)
        await _set_status(db_session, store_with_devices, "cash2", online=True)
        await login_as("line1")
        assert (await client.get("/api/statuses/offline-cash")).json()["offline"] == []

    async def test_unprobed_device_not_reported_offline(
        self, client, login_as, store_with_devices
    ):
        """Ещё не проверяли — не значит «офлайн»."""
        await login_as("line1")
        assert (await client.get("/api/statuses/offline-cash")).json()["offline"] == []


class TestAlerts:
    async def test_lists_active(self, client, login_as, store, db_session):
        db_session.add(
            Alert(store_id=store.id, severity="zero", message="Магазин M16: нет интернета")
        )
        await db_session.commit()
        await login_as("line1")
        data = (await client.get("/api/alerts")).json()
        assert data["alerts"][0]["store_code"] == "M16"
        assert data["alerts"][0]["acknowledged"] is False

    async def test_ack(self, client, login_as, store, db_session):
        alert = Alert(store_id=store.id, severity="low", message="мало")
        db_session.add(alert)
        await db_session.commit()

        await login_as("engineer")
        assert (await client.post(f"/api/alerts/{alert.id}/ack")).status_code == 200
        await db_session.refresh(alert)
        assert alert.acknowledged_by is not None


class TestAnalytics:
    async def test_fleet_summary(self, client, login_as, store, db_session):
        db_session.add_all(
            [
                BalanceSnapshot(
                    store_id=store.id, balance=1000.0, unit="MB", status="ok",
                    checked_at=datetime(2026, 7, 14, tzinfo=UTC),
                ),
                BalanceSnapshot(
                    store_id=store.id, balance=400.0, unit="MB", status="low",
                    checked_at=datetime(2026, 7, 15, tzinfo=UTC),
                ),
            ]
        )
        await db_session.commit()

        await login_as("line1")
        data = (await client.get("/api/analytics/fleet")).json()
        assert data["stores_total"] == 1
        assert data["by_status"] == {"low": 1}
        assert data["by_region"] == {"Toshkent": {"low": 1}}
        # 1000 → 400 между замерами = 600 израсходовано
        assert data["top_consumers"][0]["used"] == 600.0
        assert data["lowest_balance"][0]["balance"] == 400.0

    async def test_operator_breakdown(self, client, login_as, store, db_session):
        store.sim_operator = "Uzmobile (UzTelecom)"
        await db_session.commit()
        await login_as("line1")
        data = (await client.get("/api/analytics/fleet")).json()
        assert data["by_operator"] == {"Uzmobile (UzTelecom)": 1}

    async def test_empty_fleet(self, client, login_as):
        await login_as("line1")
        data = (await client.get("/api/analytics/fleet")).json()
        assert data["stores_total"] == 0


class TestBalanceHistory:
    async def test_returns_snapshots_and_consumption(
        self, client, login_as, store, db_session
    ):
        db_session.add_all(
            [
                BalanceSnapshot(
                    store_id=store.id, balance=2000.0, unit="MB", status="ok",
                    checked_at=datetime(2026, 7, 14, tzinfo=UTC),
                ),
                BalanceSnapshot(
                    store_id=store.id, balance=1500.0, unit="MB", status="ok",
                    checked_at=datetime(2026, 7, 15, tzinfo=UTC),
                ),
            ]
        )
        await db_session.commit()
        await login_as("line1")
        data = (await client.get(f"/api/stores/{store.id}/balance/history")).json()
        assert len(data["snapshots"]) == 2
        assert data["consumption"][0]["used"] == 500.0

    async def test_topup_not_counted_as_consumption(
        self, client, login_as, store, db_session
    ):
        """Рост остатка — это пополнение, а не отрицательный расход."""
        db_session.add_all(
            [
                BalanceSnapshot(
                    store_id=store.id, balance=100.0, unit="MB", status="low",
                    checked_at=datetime(2026, 7, 14, tzinfo=UTC),
                ),
                BalanceSnapshot(
                    store_id=store.id, balance=5000.0, unit="MB", status="ok",
                    checked_at=datetime(2026, 7, 15, tzinfo=UTC),
                ),
            ]
        )
        await db_session.commit()
        await login_as("line1")
        data = (await client.get(f"/api/stores/{store.id}/balance/history")).json()
        assert data["consumption"] == []

    async def test_404_unknown_store(self, client, login_as):
        await login_as("line1")
        assert (await client.get("/api/stores/999/balance/history")).status_code == 404
