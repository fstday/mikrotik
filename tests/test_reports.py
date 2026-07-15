"""Этап 7 (TDD): данные дашборда/отчётов."""
from app.models import BalanceSnapshot, Store, now_utc
from app.services.reports import (
    active_alerts,
    consumption_series,
    dashboard_rows,
    store_history,
)
from app.services.alerts import dispatch_alerts
from app.services.monitor import StoreStatus


async def _seed_store(session, mid, name):
    s = Store(mikrotik_id=mid, name=name, is_active=True)
    session.add(s)
    await session.commit()
    await session.refresh(s)
    return s


async def test_dashboard_rows_uses_latest_snapshot(db_session):
    store = await _seed_store(db_session, "OLMA-001", "Olma A")
    from datetime import timedelta

    old = BalanceSnapshot(store_id=store.id, balance=1.0, status="low", checked_at=now_utc() - timedelta(hours=1))
    new = BalanceSnapshot(store_id=store.id, balance=99.0, status="ok", checked_at=now_utc())
    db_session.add_all([old, new])
    await db_session.commit()

    rows = await dashboard_rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == "ok"
    assert rows[0].balance == 99.0
    assert rows[0].store.name == "Olma A"


async def test_dashboard_rows_store_without_snapshot_is_unknown(db_session):
    await _seed_store(db_session, "OLMA-002", "Olma B")
    rows = await dashboard_rows(db_session)
    assert rows[0].status == "unknown"
    assert rows[0].balance is None


async def test_store_history_returns_snapshots_desc(db_session):
    store = await _seed_store(db_session, "OLMA-003", "Olma C")
    from datetime import timedelta

    db_session.add_all(
        [
            BalanceSnapshot(store_id=store.id, balance=1.0, status="low", checked_at=now_utc() - timedelta(hours=2)),
            BalanceSnapshot(store_id=store.id, balance=2.0, status="low", checked_at=now_utc()),
        ]
    )
    await db_session.commit()
    history = await store_history(db_session, store.id)
    assert [h.balance for h in history] == [2.0, 1.0]


async def test_consumption_series_computes_usage_between_snapshots(db_session):
    store = await _seed_store(db_session, "OLMA-777", "Olma History")
    from datetime import timedelta

    base = now_utc()
    # остаток: 1000 -> 700 (расход 300) -> 1200 (пополнение, пропуск) -> 900 (расход 300)
    db_session.add_all(
        [
            BalanceSnapshot(store_id=store.id, balance=1000, unit="MB", status="ok", checked_at=base - timedelta(days=3)),
            BalanceSnapshot(store_id=store.id, balance=700, unit="MB", status="low", checked_at=base - timedelta(days=2)),
            BalanceSnapshot(store_id=store.id, balance=1200, unit="MB", status="ok", checked_at=base - timedelta(days=1)),
            BalanceSnapshot(store_id=store.id, balance=900, unit="MB", status="ok", checked_at=base),
        ]
    )
    await db_session.commit()

    series = await consumption_series(db_session, store.id)
    used = [p.used for p in series]
    assert used == [300, 300]  # пополнение (700->1200) не считается расходом


async def test_active_alerts_lists_unresolved(db_session):
    store = await _seed_store(db_session, "OLMA-004", "Olma D")

    async def notifier(text):
        return True

    await dispatch_alerts(
        db_session,
        [StoreStatus(store.id, store.mikrotik_id, store.name, "zero")],
        notifier,
    )
    alerts = await active_alerts(db_session)
    assert len(alerts) == 1
    assert alerts[0].severity == "zero"
