"""Этап 3 (TDD): MikrotikClient — парсинг, фильтр disabled, ошибки REST."""
import httpx
import pytest
import respx

from app.clients.mikrotik import MikrotikClient, MikrotikError, parse_comment

BASE = "https://router.test"
LIST = "olma-stores"

ADDRESS_LIST_URL = f"{BASE}/rest/ip/firewall/address-list"

SAMPLE = [
    {
        ".id": "*1",
        "list": "olma-stores",
        "address": "10.6.10.0/24",
        "comment": "id=OLMA-001;name=Olma Chilanzar;sim=+998901112233;lte=lte1",
        "disabled": "false",
    },
    {
        ".id": "*2",
        "list": "olma-stores",
        "address": "10.6.11.0/24",
        "comment": "id=OLMA-002;name=Olma Yunusabad;sim=+998901112244;lte=lte1",
        "disabled": "false",
    },
    {
        ".id": "*3",
        "list": "olma-stores",
        "address": "10.6.12.0/24",
        "comment": "id=OLMA-003;name=Olma Sergeli;sim=+998901112255;lte=lte1",
        "disabled": "true",
    },
]


def make_client() -> MikrotikClient:
    return MikrotikClient(
        base_url=BASE,
        user="olma-svc",
        password="secret",
        verify_ssl=False,
        address_list=LIST,
        timeout=5.0,
    )


# --- parse_comment ------------------------------------------------------------

def test_parse_comment_extracts_all_fields():
    parsed = parse_comment("id=OLMA-001;name=Olma Chilanzar;sim=+998901112233;lte=lte1")
    assert parsed == {
        "id": "OLMA-001",
        "name": "Olma Chilanzar",
        "sim": "+998901112233",
        "lte": "lte1",
    }


def test_parse_comment_tolerates_spaces_and_empty():
    assert parse_comment(" id = OLMA-9 ; name = Olma Test ") == {
        "id": "OLMA-9",
        "name": "Olma Test",
    }
    assert parse_comment("") == {}
    assert parse_comment(None) == {}


# --- get_active_stores --------------------------------------------------------

@respx.mock
async def test_get_active_stores_parses_and_filters_disabled():
    route = respx.get(ADDRESS_LIST_URL).mock(
        return_value=httpx.Response(200, json=SAMPLE)
    )
    client = make_client()
    stores = await client.get_active_stores()

    # запрошен нужный список
    assert route.called
    assert route.calls.last.request.url.params["list"] == LIST

    # disabled-запись отфильтрована → 2 активных
    assert [s.mikrotik_id for s in stores] == ["OLMA-001", "OLMA-002"]
    first = stores[0]
    assert first.name == "Olma Chilanzar"
    assert first.subnet == "10.6.10.0/24"
    assert first.sim_number == "+998901112233"
    assert first.lte_interface == "lte1"
    assert first.is_active is True


@respx.mock
async def test_get_active_stores_uses_basic_auth():
    route = respx.get(ADDRESS_LIST_URL).mock(
        return_value=httpx.Response(200, json=[])
    )
    await make_client().get_active_stores()
    assert route.calls.last.request.headers["authorization"].startswith("Basic ")


@respx.mock
async def test_get_active_stores_raises_on_http_error():
    respx.get(ADDRESS_LIST_URL).mock(return_value=httpx.Response(401))
    with pytest.raises(MikrotikError):
        await make_client().get_active_stores()


@respx.mock
async def test_get_active_stores_raises_on_connection_error():
    respx.get(ADDRESS_LIST_URL).mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(MikrotikError):
        await make_client().get_active_stores()


@respx.mock
async def test_get_active_stores_skips_entries_without_id():
    respx.get(ADDRESS_LIST_URL).mock(
        return_value=httpx.Response(
            200,
            json=[{".id": "*9", "address": "10.6.99.0/24", "comment": "name=No Id"}],
        )
    )
    stores = await make_client().get_active_stores()
    # без id запись пропускается (не валидный магазин)
    assert stores == []
