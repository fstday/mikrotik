"""Монитор: классификация статусов, снимки, устойчивость к падениям."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import BalanceSnapshot, Store
from app.providers.balance import BalanceProvider, NullBalanceProvider
from app.schemas import BalanceResult
from app.services.monitor import (
    check_store,
    check_stores,
    classify_status,
    load_active_stores,
)


class StubProvider(BalanceProvider):
    def __init__(self, result: BalanceResult | None = None, exc: Exception | None = None):
        self._result = result or BalanceResult(balance=1000.0, unit="MB")
        self._exc = exc
        self.calls = 0

    async def get_balance(self, store):
        self.calls += 1
        if self._exc:
            raise self._exc
        return self._result


class TestClassify:
    @pytest.mark.parametrize(
        "balance,expected",
        [(None, "unknown"), (0, "zero"), (-5, "zero"), (100, "low"), (500, "ok"), (900, "ok")],
    )
    def test_thresholds(self, balance, expected):
        assert classify_status(balance, low_threshold=500) == expected

    def test_unsupported_wins_over_none(self):
        """«Не поддерживается» — это не «нет данных»: такой магазин не алертит."""
        assert classify_status(None, low_threshold=500, unsupported=True) == "unsupported"


class TestCheckStore:
    async def test_saves_snapshot(self, db_session, store):
        provider = StubProvider(BalanceResult(balance=35829.0, unit="MB"))
        status = await check_store(
            db_session, store, provider, low_threshold=500, unit="MB"
        )
        await db_session.commit()
        assert status.status == "ok"
        snap = (await db_session.execute(select(BalanceSnapshot))).scalar_one()
        assert snap.balance == 35829.0
        assert snap.store_id == store.id

    async def test_records_operator_from_provider(self, db_session, store):
        provider = StubProvider(
            BalanceResult(balance=1.0, unit="MB", sim_operator="Uzmobile", sim_imsi="4340812")
        )
        await check_store(db_session, store, provider, low_threshold=500, unit="MB")
        await db_session.commit()
        await db_session.refresh(store)
        assert store.sim_operator == "Uzmobile"
        assert store.sim_imsi == "4340812"

    async def test_provider_failure_does_not_raise(self, db_session, store):
        """Падение одного магазина не должно валить всю пачку."""
        provider = StubProvider(exc=RuntimeError("роутер недоступен"))
        status = await check_store(
            db_session, store, provider, low_threshold=500, unit="MB"
        )
        await db_session.commit()
        assert status.status == "unknown"
        assert "роутер недоступен" in status.error
        snap = (await db_session.execute(select(BalanceSnapshot))).scalar_one()
        assert snap.raw["error"] == "роутер недоступен"

    async def test_unsupported_saved(self, db_session, store):
        status = await check_store(
            db_session, store, NullBalanceProvider(), low_threshold=500, unit="MB"
        )
        await db_session.commit()
        assert status.status == "unsupported"


class TestCheckStores:
    async def test_counts_and_problems(self, db_session, store):
        provider = StubProvider(BalanceResult(balance=0.0, unit="MB"))
        result = await check_stores(
            db_session, [store], provider, low_threshold=500, unit="MB"
        )
        assert result.stores_total == 1
        assert result.snapshots_created == 1
        assert result.problem_store_ids == ["M16"]

    async def test_ok_store_not_problem(self, db_session, store):
        provider = StubProvider(BalanceResult(balance=9000.0, unit="MB"))
        result = await check_stores(
            db_session, [store], provider, low_threshold=500, unit="MB"
        )
        assert result.problem_store_ids == []

    async def test_unsupported_never_alerts(self, db_session, store):
        result = await check_stores(
            db_session, [store], NullBalanceProvider(), low_threshold=500, unit="MB"
        )
        assert result.problem_store_ids == []


class TestLoadStores:
    async def test_loads_only_active(self, db_session, store):
        db_session.add(Store(code="OLD", name="OLD", region="R", is_active=False))
        await db_session.commit()
        stores = await load_active_stores(db_session)
        assert [s.code for s in stores] == ["M16"]

    async def test_filters_by_ids(self, db_session, store):
        db_session.add(Store(code="B2", name="B2", region="R"))
        await db_session.commit()
        stores = await load_active_stores(db_session, [store.id])
        assert [s.code for s in stores] == ["M16"]

    async def test_empty_ids_gives_nothing(self, db_session, store):
        assert await load_active_stores(db_session, []) == []
