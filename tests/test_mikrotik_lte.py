"""REST-клиент RouterOS: пути и ошибки. Ответы — как у живого роутера M16."""
from __future__ import annotations

import httpx
import pytest
import respx

from app.clients.mikrotik import MikrotikError, MikrotikRestClient
from app.clients.mikrotik_lte import MikrotikLteClient

HOST = "10.1.0.1"
BASE = f"http://{HOST}/rest"


def make_client() -> MikrotikLteClient:
    return MikrotikLteClient(HOST, "olma-svc", "pw", scheme="http", timeout=1.0)


class TestLteMonitor:
    @respx.mock
    async def test_returns_operator_and_imsi(self):
        respx.post(f"{BASE}/interface/lte/monitor").mock(
            return_value=httpx.Response(
                200,
                json=[{"imsi": "434081234567890", "current-operator": "UZMOBILE"}],
            )
        )
        data = await make_client().lte_monitor("lte1")
        assert data["imsi"] == "434081234567890"

    @respx.mock
    async def test_handles_dict_response(self):
        respx.post(f"{BASE}/interface/lte/monitor").mock(
            return_value=httpx.Response(200, json={"imsi": "434081"})
        )
        assert (await make_client().lte_monitor("lte1"))["imsi"] == "434081"

    @respx.mock
    async def test_empty_response(self):
        respx.post(f"{BASE}/interface/lte/monitor").mock(
            return_value=httpx.Response(200, json=[])
        )
        assert await make_client().lte_monitor("lte1") == {}


class TestAtChat:
    @respx.mock
    async def test_sends_ussd_command(self):
        route = respx.post(f"{BASE}/interface/lte/at-chat").mock(
            return_value=httpx.Response(200, json=[{"output": "+MSTK: 15\r\nOK"}])
        )
        out = await make_client().send_ussd("lte1", "*100*2#")
        assert out == "+MSTK: 15\r\nOK"
        assert route.calls.last.request.content == (
            b'{"number":"lte1","input":"AT+CUSD=1,\\"*100*2#\\",15"}'.replace(b" ", b"")
        ) or b"*100*2#" in route.calls.last.request.content

    @respx.mock
    async def test_missing_output_field(self):
        respx.post(f"{BASE}/interface/lte/at-chat").mock(
            return_value=httpx.Response(200, json=[{}])
        )
        assert await make_client().at_chat("lte1", "AT") == ""


class TestSms:
    @respx.mock
    async def test_inbox(self):
        respx.get(f"{BASE}/tool/sms/inbox").mock(
            return_value=httpx.Response(200, json=[{".id": "*1", "pdu": "0791"}])
        )
        assert len(await make_client().sms_inbox()) == 1

    @respx.mock
    async def test_settings(self):
        respx.get(f"{BASE}/tool/sms").mock(
            return_value=httpx.Response(
                200, json={"receive-enabled": "true", "sms-storage": "sim"}
            )
        )
        assert (await make_client().sms_settings())["receive-enabled"] == "true"

    @respx.mock
    async def test_remove(self):
        route = respx.delete(f"{BASE}/tool/sms/inbox/*1").mock(
            return_value=httpx.Response(204)
        )
        await make_client().sms_remove("*1")
        assert route.called

    @respx.mock
    async def test_remove_many(self):
        respx.delete(url__regex=rf"{BASE}/tool/sms/inbox/.*").mock(
            return_value=httpx.Response(204)
        )
        assert await make_client().sms_remove_many(["*1", "*2", "*3"]) == 3

    @respx.mock
    async def test_lte_interfaces(self):
        respx.get(f"{BASE}/interface/lte").mock(
            return_value=httpx.Response(200, json=[{"name": "lte1"}])
        )
        assert (await make_client().lte_interfaces())[0]["name"] == "lte1"


class TestErrors:
    @respx.mock
    async def test_http_error_wrapped(self):
        respx.get(f"{BASE}/tool/sms/inbox").mock(return_value=httpx.Response(401))
        with pytest.raises(MikrotikError, match="401"):
            await make_client().sms_inbox()

    @respx.mock
    async def test_connection_error_wrapped(self):
        respx.get(f"{BASE}/tool/sms/inbox").mock(
            side_effect=httpx.ConnectError("нет связи")
        )
        with pytest.raises(MikrotikError, match="Сбой связи"):
            await make_client().sms_inbox()

    @respx.mock
    async def test_empty_body_returns_none(self):
        respx.get(f"{BASE}/system/resource").mock(return_value=httpx.Response(200, content=b""))
        assert await make_client().get("system/resource") is None

    async def test_https_scheme(self):
        client = MikrotikRestClient(HOST, "u", "p", scheme="https")
        assert client._url("system/resource") == f"https://{HOST}/rest/system/resource"
