"""Этап 5 (TDD): классификация баланса, PendingBalanceProvider, пайплайн e2e."""
import pytest
from sqlalchemy import select

from app.models import BalanceSnapshot, Store
from app.providers.balance import (
    BalanceProvider,
    BalanceResult,
    PendingBalanceProvider,
)
from app.schemas import StoreInfo
from app.services.monitor import classify_status, run_pipeline


# --- classify_status ----------------------------------------------------------

@pytest.mark.parametrize(
    "balance,expected",
    [
        (None, "unknown"),
        (0, "zero"),
        (-1, "zero"),
        (3.0, "low"),
        (4.99, "low"),
        (5.0, "ok"),
        (100.0, "ok"),
    ],
)
def test_classify_status(balance, expected):
    assert classify_status(balance, low_threshold=5.0) == expected


# --- PendingBalanceProvider ---------------------------------------------------

async def test_pending_provider_returns_no_data():
    provider = PendingBalanceProvider()
    result = await provider.get_balance(StoreInfo(mikrotik_id="OLMA-1", name="A"))
    assert isinstance(result, BalanceResult)
    assert result.balance is None
    assert result.raw == {"provider": "pending"}


# --- Пайплайн e2e -------------------------------------------------------------

class FakeMikrotik:
    def __init__(self, stores):
        self._stores = stores

    async def get_active_stores(self):
        return self._stores


class FakeProvider(BalanceProvider):
    def __init__(self, balances):
        self._balances = balances

    async def get_balance(self, store):
        return BalanceResult(
            balance=self._balances.get(store.mikrotik_id), unit="MB"
        )


async def test_run_pipeline_syncs_and_snapshots_with_statuses(db_session):
    mk = FakeMikrotik(
        [
            StoreInfo(mikrotik_id="OLMA-001", name="Ok store"),
            StoreInfo(mikrotik_id="OLMA-002", name="Low store"),
            StoreInfo(mikrotik_id="OLMA-003", name="Zero store"),
        ]
    )
    provider = FakeProvider({"OLMA-001": 50.0, "OLMA-002": 2.0, "OLMA-003": 0.0})

    result = await run_pipeline(
        db_session, mk, provider, low_threshold=5.0, unit="MB"
    )

    # магазины синхронизированы
    stores = (await db_session.execute(select(Store))).scalars().all()
    assert len(stores) == 3

    # по снимку на магазин с верным статусом
    snaps = (await db_session.execute(select(BalanceSnapshot))).scalars().all()
    by_status = {s.status for s in snaps}
    assert by_status == {"ok", "low", "zero"}
    assert len(snaps) == 3

    # проблемные (low+zero) отражены в результате
    assert set(result.problem_store_ids) == {"OLMA-002", "OLMA-003"}


async def test_run_pipeline_with_pending_provider_marks_unknown(db_session):
    mk = FakeMikrotik([StoreInfo(mikrotik_id="OLMA-001", name="Store")])
    result = await run_pipeline(
        db_session, mk, PendingBalanceProvider(), low_threshold=5.0, unit="MB"
    )
    snap = (await db_session.execute(select(BalanceSnapshot))).scalar_one()
    assert snap.status == "unknown"
    assert snap.balance is None
    assert result.problem_store_ids == []  # unknown не считается проблемой
