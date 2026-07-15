"""Архитектура v2 (TDD): OD как источник магазинов, Mikrotik как источник баланса."""
from app.clients.od import StubODClient
from app.providers.balance import MikrotikBalanceProvider, PendingBalanceProvider
from app.schemas import BalanceResult, StoreInfo


async def test_stub_od_returns_stores_with_router_host():
    stores = await StubODClient().get_active_stores()
    assert len(stores) >= 1
    assert all(s.mikrotik_host for s in stores)  # у каждого магазина адрес роутера
    assert stores[0].mikrotik_id.startswith("OLMA-")


async def test_stub_od_accepts_custom_stores():
    custom = [StoreInfo(mikrotik_id="X-1", name="X", mikrotik_host="1.2.3.4")]
    assert await StubODClient(custom).get_active_stores() == custom


async def test_pending_provider_returns_no_data():
    r = await PendingBalanceProvider().get_balance(StoreInfo(mikrotik_id="A", name="A"))
    assert r.balance is None
    assert r.raw == {"provider": "pending"}


async def test_mikrotik_provider_without_fetch_is_unknown():
    store = StoreInfo(mikrotik_id="A", name="A", mikrotik_host="10.0.0.1")
    r = await MikrotikBalanceProvider(fetch=None).get_balance(store)
    assert r.balance is None
    assert r.raw["host"] == "10.0.0.1"


async def test_mikrotik_provider_without_host_is_unknown():
    store = StoreInfo(mikrotik_id="A", name="A", mikrotik_host=None)

    async def fetch(host):  # не должен вызваться без host
        raise AssertionError("fetch не должен вызываться без mikrotik_host")

    r = await MikrotikBalanceProvider(fetch=fetch).get_balance(store)
    assert r.balance is None


async def test_mikrotik_provider_uses_fetch_when_available():
    store = StoreInfo(mikrotik_id="A", name="A", mikrotik_host="10.0.0.9")
    seen = {}

    async def fetch(host):
        seen["host"] = host
        return BalanceResult(balance=1234.0, unit="MB", raw={"src": "ussd"})

    r = await MikrotikBalanceProvider(fetch=fetch).get_balance(store)
    assert seen["host"] == "10.0.0.9"
    assert r.balance == 1234.0
    assert r.unit == "MB"
