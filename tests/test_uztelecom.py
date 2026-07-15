"""Провайдер остатка интернета Uzmobile: USSD → SMS → PDU → МБ."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.providers.uztelecom import (
    UzmobileUssdBalanceProvider,
    parse_expires_at,
    parse_internet_mb,
)
from tests.fixtures.pdu_samples import (
    AD_SMS_GSM7_PDU,
    BALANCE_SMS_INTERNET_MB,
    BALANCE_SMS_PARTS,
    BALANCE_SMS_TEXT,
)

UZMOBILE_IMSI = "434081234567890"
BEELINE_IMSI = "434041234567890"

# Реальные PDU-фикстуры сняты 2026-07-14 17:02:40+05:00 (= 12:02:40 UTC). Провайдер
# отбрасывает несвежие SMS, поэтому «сейчас» в тестах фиксируем рядом с этой датой —
# иначе эталонная SMS законно отсеивается как позавчерашняя.
FIXTURE_NOW = datetime(2026, 7, 14, 12, 3, 0, tzinfo=UTC)


class FakeLteClient:
    """Подделка роутера.

    `inbox` — что уже лежит на SIM до проверки (реклама, старьё).
    `delivers` — что оператор пришлёт В ОТВЕТ на USSD (как в жизни: сначала запрос,
    через ~25сSMS). Заранее положенная балансовая SMS была бы нереалистична — её
    снесла бы предпроверочная чистка, что тест и поймал.
    """

    def __init__(
        self, *, inbox=None, delivers=None, imsi=UZMOBILE_IMSI, operator="UZMOBILE"
    ):
        self._inbox = list(inbox or [])
        self._delivers = list(delivers or [])
        self._imsi = imsi
        self._operator = operator
        self.ussd_sent: list[str] = []
        self.removed: list[str] = []
        self.monitor_calls = 0
        self.inbox_reads = 0
        # Что лежало в инбоксе на момент отправки USSD — для проверки порядка чистки.
        self.inbox_size_at_ussd: int | None = None

    async def lte_monitor(self, interface):
        self.monitor_calls += 1
        return {"imsi": self._imsi, "current-operator": self._operator}

    async def send_ussd(self, interface, code):
        self.inbox_size_at_ussd = len(self._inbox)
        self.ussd_sent.append(code)
        self._inbox.extend(self._delivers)  # оператор ответил SMS
        return "+MSTK: 15, D8080102000100000000\r\nOK"

    async def sms_inbox(self):
        self.inbox_reads += 1
        return list(self._inbox)

    async def sms_remove_many(self, ids):
        self.removed.extend(ids)
        self._inbox = [e for e in self._inbox if e[".id"] not in ids]
        return len(ids)


def make_inbox(parts=BALANCE_SMS_PARTS, *, start_id=0x20):
    return [
        {".id": f"*{start_id + i:X}", "pdu": pdu, "phone": "UZTELECOM"}
        for i, pdu in enumerate(parts)
    ]


def make_provider(client: FakeLteClient, settings: Settings | None = None):
    settings = settings or Settings(
        balance_ussd_wait_seconds=0, balance_ussd_retries=2, balance_ussd_retry_backoff=1
    )
    sleeps: list[float] = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    provider = UzmobileUssdBalanceProvider(
        settings,
        client_factory=lambda host: client,
        sleep=fake_sleep,
        now=lambda: FIXTURE_NOW,
    )
    return provider, sleeps


def make_store(**kwargs):
    defaults = {
        "id": 1,
        "code": "M16",
        "name": "M16",
        "gateway_ip": "10.1.0.1",
        "lte_interface": "lte1",
        "balance_provider": None,
        "password_encrypted": b"secret-blob",
    }
    return SimpleNamespace(**{**defaults, **kwargs})


class TestParser:
    def test_parses_real_sms_text(self):
        assert parse_internet_mb(BALANCE_SMS_TEXT) == BALANCE_SMS_INTERNET_MB

    def test_parses_expiry(self):
        assert parse_expires_at(BALANCE_SMS_TEXT) == "31.07.2026 23:59:59"

    def test_converts_gb_to_mb(self):
        """Старый код брал только цифру и считал её МБ: «2 ГБ» → 2 МБ → ложный алерт."""
        assert parse_internet_mb("Business Internet: 2 гб - 31.07.2026") == 2048

    def test_latin_units(self):
        assert parse_internet_mb("Internet: 500 MB - x") == 500
        assert parse_internet_mb("Internet: 1 GB - x") == 1024

    def test_decimal_value(self):
        assert parse_internet_mb("Internet: 1.5 гб - x") == 1536

    def test_comma_decimal(self):
        assert parse_internet_mb("Internet: 2,5 гб - x") == 2560

    def test_no_internet_line(self):
        assert parse_internet_mb("Voice: 45000мин - 31.07.2026") is None

    def test_unrelated_text(self):
        assert parse_internet_mb("Реклама: подключите пакет!") is None

    def test_no_expiry(self):
        assert parse_expires_at("Internet: 100мб") is None


class TestHappyPath:
    async def test_returns_balance_from_real_sms(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.balance == BALANCE_SMS_INTERNET_MB
        assert result.unit == "MB"
        assert result.unsupported is False

    async def test_sends_correct_ussd(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        await provider.get_balance(make_store())
        assert client.ussd_sent == ["*100*2#"]

    async def test_raw_contains_text_and_expiry(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.raw["text"] == BALANCE_SMS_TEXT
        assert result.raw["expires_at"] == "31.07.2026 23:59:59"

    async def test_reports_operator_from_router(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.sim_operator == "Uzmobile (UzTelecom)"
        assert result.sim_imsi == UZMOBILE_IMSI


class TestSimStorageHygiene:
    """SIM — 30 слотов, каждая проверка кладёт 4 SMS; полный SIM молча блокирует ответ.

    Но чистить всё подряд перед запросом нельзя: ровно так был съеден собственный ответ
    на живом M16 (группа ref=0xEF до сих пор лежит там без первой части).
    """

    async def test_removes_stale_sms_before_ussd(self):
        stale = [
            {".id": "*1", "pdu": AD_SMS_GSM7_PDU, "phone": "TelecomTV"}  # 22.02.2026
        ]
        client = FakeLteClient(inbox=stale)
        provider, _ = make_provider(client)
        await provider.get_balance(make_store())
        assert "*1" in client.removed

    async def test_does_not_touch_fresh_sms_before_ussd(self):
        """Свежие SMS не трогаем — иначе можно удалить только что пришедший ответ."""
        fresh = make_inbox(start_id=0x50)  # те же PDU, что и балансовые (свежие)
        client = FakeLteClient(inbox=fresh)
        provider, _ = make_provider(client)
        await provider.get_balance(make_store())
        assert client.inbox_size_at_ussd == len(fresh)  # к моменту USSD всё на месте

    async def test_removes_only_consumed_sms_after_parsing(self):
        stale = [{".id": "*1", "pdu": AD_SMS_GSM7_PDU, "phone": "TelecomTV"}]
        client = FakeLteClient(inbox=stale, delivers=make_inbox())
        provider, _ = make_provider(client)
        await provider.get_balance(make_store())
        consumed = [i for i in client.removed if i.startswith("*2")]
        assert len(consumed) == 4  # четыре части балансовой SMS

    async def test_nothing_removed_when_inbox_empty(self):
        client = FakeLteClient()
        provider, _ = make_provider(client)
        await provider.get_balance(make_store())
        assert client.removed == []

    async def test_purges_oldest_when_storage_nearly_full(self):
        """Если места почти нет — ответу негде приземлиться, чистим самые старые."""
        packed = [
            {".id": f"*{0x60 + i:X}", "pdu": BALANCE_SMS_PARTS[i % 4], "phone": "UZTELECOM"}
            for i in range(28)
        ]
        client = FakeLteClient(inbox=packed)
        provider, _ = make_provider(client)
        await provider.get_balance(make_store())
        assert client.inbox_size_at_ussd <= 20


class TestRetries:
    async def test_waits_up_to_five_minutes(self):
        """На M16 части приходили позже 180с — окно в 3 минуты давало ложное «не пришла»."""
        settings = Settings(
            balance_ussd_wait_seconds=20,
            balance_ussd_retries=4,
            balance_ussd_retry_backoff=2,
        )
        client = FakeLteClient(inbox=[])  # SMS так и не приходит
        provider, sleeps = make_provider(client, settings)
        await provider.get_balance(make_store())
        assert sleeps == [20, 40, 80, 160]
        assert sum(sleeps) == 300  # пять минут

    async def test_stops_retrying_once_sms_arrives(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, sleeps = make_provider(client)
        await provider.get_balance(make_store())
        assert len(sleeps) == 1  # с первой попытки

    async def test_timeout_returns_unknown_not_unsupported(self):
        client = FakeLteClient(inbox=[])
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.balance is None
        assert result.unsupported is False  # это «не дождались», а не «не умеем»
        assert "SMS" in result.raw["error"]


class TestFiltering:
    async def test_ignores_ads_from_other_senders(self):
        client = FakeLteClient(
            inbox=[{".id": "*1", "pdu": AD_SMS_GSM7_PDU, "phone": "TelecomTV"}],
            delivers=make_inbox(),
        )
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.balance == BALANCE_SMS_INTERNET_MB

    async def test_balance_read_from_single_part_without_full_set(self):
        """Часть 2 сама содержит «Internet: 35829мб» — комплекта ждать незачем.

        Реальный случай с M16: группа ref=0xEF пришла без первой части, и старый код
        возвращал «нет данных», хотя баланс уже был на руках. Legacy-скрипт заказчика
        именно поэтому и работал всегда — он не требовал комплекта.
        """
        client = FakeLteClient(delivers=make_inbox(BALANCE_SMS_PARTS[1:]))  # частей 1 нет
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.balance == BALANCE_SMS_INTERNET_MB
        assert result.unit == "MB"

    async def test_only_part_two_is_enough(self):
        client = FakeLteClient(delivers=make_inbox([BALANCE_SMS_PARTS[1]]))
        provider, _ = make_provider(client)
        assert (await provider.get_balance(make_store())).balance == BALANCE_SMS_INTERNET_MB

    async def test_incomplete_raw_marks_missing_parts(self):
        client = FakeLteClient(delivers=make_inbox(BALANCE_SMS_PARTS[1:]))
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.raw["complete"] is False
        assert "Internet: 35829мб" in result.raw["text"]

    async def test_complete_set_marked_complete(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.raw["complete"] is True
        assert result.raw["text"] == BALANCE_SMS_TEXT

    async def test_part_without_internet_line_gives_no_balance(self):
        """Пришла только часть про Voice — цифры интернета в ней нет, врать нельзя."""
        client = FakeLteClient(delivers=make_inbox([BALANCE_SMS_PARTS[0]]))
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.balance is None
        assert result.unsupported is False

    async def test_broken_pdu_ignored(self):
        client = FakeLteClient(
            delivers=[{".id": "*1", "pdu": "не-hex", "phone": "UZTELECOM"}, *make_inbox()]
        )
        provider, _ = make_provider(client)
        assert (await provider.get_balance(make_store())).balance == BALANCE_SMS_INTERNET_MB

    async def test_entry_without_pdu_ignored(self):
        client = FakeLteClient(
            delivers=[{".id": "*1", "phone": "UZTELECOM", "message": "?????"}, *make_inbox()]
        )
        provider, _ = make_provider(client)
        assert (await provider.get_balance(make_store())).balance == BALANCE_SMS_INTERNET_MB

    async def test_stale_sms_not_reported_as_current_balance(self):
        """Позавчерашняя SMS не должна выдаваться за сегодняшний остаток.

        В legacy фильтра свежести не было вовсе, а «самую свежую» он искал сравнением
        строк-timestamp'ов, где «feb» больше «dec».
        """
        settings = Settings(
            balance_ussd_wait_seconds=0, balance_ussd_retries=1, balance_ussd_retry_backoff=1
        )
        client = FakeLteClient(delivers=make_inbox())

        async def fake_sleep(_seconds):
            return None

        provider = UzmobileUssdBalanceProvider(
            settings,
            client_factory=lambda host: client,
            sleep=fake_sleep,
            # Проверяем неделю спустя после даты фикстур.
            now=lambda: FIXTURE_NOW + timedelta(days=7),
        )
        result = await provider.get_balance(make_store())
        assert result.balance is None
        assert "SMS" in result.raw["error"]


class TestOtherOperators:
    async def test_beeline_sim_is_unsupported_not_unknown(self):
        client = FakeLteClient(imsi=BEELINE_IMSI, operator="Beeline")
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.unsupported is True
        assert result.sim_operator == "Beeline (Unitel)"
        # Код известен, но формат ответа не проверен — в USSD не лезем.
        assert result.raw["ussd_known"] == "*103#"
        assert client.ussd_sent == []

    async def test_unknown_operator_unsupported(self):
        client = FakeLteClient(imsi="99999999999", operator="Кто-то")
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.unsupported is True

    async def test_manual_override_forces_uzmobile(self):
        """ISP=Comnet, но симка Uzmobile — реальный случай (магазин M103)."""
        client = FakeLteClient(delivers=make_inbox(), imsi=None, operator="Comnet")
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store(balance_provider="uzmobile"))
        assert result.balance == BALANCE_SMS_INTERNET_MB
        assert client.ussd_sent == ["*100*2#"]


class TestNoStoreCredentials:
    """Решение: интеграция ходит под общим сервисным кредом, пароль магазина — для людей."""

    async def test_provider_never_touches_store_password(self, monkeypatch):
        import app.crypto as crypto_module

        def explode(*args, **kwargs):
            raise AssertionError("Провайдер не должен расшифровывать пароль магазина")

        monkeypatch.setattr(crypto_module.PasswordCipher, "decrypt", explode)

        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store())
        assert result.balance == BALANCE_SMS_INTERNET_MB

    async def test_client_built_with_service_credentials(self):
        settings = Settings(
            mikrotik_svc_user="olma-svc",
            mikrotik_svc_password="сервисный-пароль",
            balance_ussd_wait_seconds=0,
        )
        captured = {}

        class Spy(FakeLteClient):
            pass

        provider = UzmobileUssdBalanceProvider(settings)
        built = provider._default_client("10.1.0.1")
        assert built._auth == ("olma-svc", "сервисный-пароль")


class TestNoHost:
    async def test_store_without_address_unsupported(self):
        client = FakeLteClient()
        provider, _ = make_provider(client)
        result = await provider.get_balance(make_store(gateway_ip=None, mikrotik_dns=None))
        assert result.unsupported is True
        assert "адрес" in result.raw["error"]

    async def test_falls_back_to_dns_when_no_ip(self):
        client = FakeLteClient(delivers=make_inbox())
        provider, _ = make_provider(client)
        store = make_store(gateway_ip=None, mikrotik_dns="mikrot.m16.xrnet.dc")
        assert (await provider.get_balance(store)).balance == BALANCE_SMS_INTERNET_MB
