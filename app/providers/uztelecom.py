"""Остаток интернета на SIM Uzmobile (UzTelecom) через USSD *100*2# + SMS.

Механизм подтверждён на живом роутере магазина M16 (10.1.0.1) 2026-07-15:
USSD-ответ говорит лишь «Ожидайте SMS с информацией», а сам остаток оператор
присылает отдельной многочастной SMS от отправителя UZTELECOM.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.clients.mikrotik_lte import MikrotikLteClient
from app.config import Settings
from app.providers.balance import BalanceProvider
from app.providers.operators import UZMOBILE_USSD, resolve_operator
from app.providers.pdu import DecodedSms, assemble_parts, decode_pdu
from app.schemas import BalanceResult

SENDER = "UZTELECOM"
# SIM держит 30 SMS, каждая проверка кладёт 4. Если занято больше — ответу может
# не хватить места, поэтому подчищаем самые старые до запаса в _SIM_KEEP.
_SIM_HEADROOM = 20
_SIM_KEEP = 16


@dataclass
class BalanceSms:
    """Разобранный ответ оператора."""

    balance_mb: float | None
    text: str
    complete: bool  # собрались ли все части (на цифру не влияет)
    expires_at: str | None
# Юниты, в которых оператор присылает остаток. Парсим, а не предполагаем:
# «2 ГБ», принятые за 2 МБ, — это ложный алерт о нулевом балансе.
_UNIT_TO_MB = {"мб": 1, "mb": 1, "гб": 1024, "gb": 1024}
_INTERNET_RE = re.compile(r"Internet:\s*([\d.,]+)\s*(мб|mb|гб|gb)", re.IGNORECASE)
_EXPIRES_RE = re.compile(r"Internet:[^-]*-\s*([\d.]{10}\s[\d:]{8})", re.IGNORECASE)
# Оператор шлёт рекламу с тех же коротких номеров — балансовую SMS узнаём по маркеру.
_BALANCE_MARKER = "Internet:"


def parse_internet_mb(text: str) -> float | None:
    """Достать остаток интернета из текста SMS и привести к МБ."""
    match = _INTERNET_RE.search(text)
    if not match:
        return None
    raw_value, unit = match.group(1), match.group(2).lower()
    try:
        value = float(raw_value.replace(",", "."))
    except ValueError:
        return None
    return value * _UNIT_TO_MB[unit]


def parse_expires_at(text: str) -> str | None:
    match = _EXPIRES_RE.search(text)
    return match.group(1) if match else None


def _decode_inbox(entries: list[dict]) -> list[tuple[dict, DecodedSms]]:
    decoded: list[tuple[dict, DecodedSms]] = []
    for entry in entries:
        pdu = entry.get("pdu")
        if not pdu:
            continue
        try:
            decoded.append((entry, decode_pdu(pdu)))
        except ValueError:
            continue  # битую запись просто игнорируем, она не наша
    return decoded


class UzmobileUssdBalanceProvider(BalanceProvider):
    """USSD *100*2# → ожидание SMS → сборка PDU → остаток в МБ.

    Проверка запускается только вручную (кнопкой), поэтому позволяем себе ждать:
    сначала фиксированная пауза, затем несколько попыток с растущим интервалом.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        client_factory=None,
        sleep=asyncio.sleep,
        now=lambda: datetime.now(UTC),
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory or self._default_client
        self._sleep = sleep
        self._now = now

    def _default_client(self, host: str) -> MikrotikLteClient:
        s = self._settings
        return MikrotikLteClient(
            host,
            s.mikrotik_svc_user,
            s.mikrotik_svc_password,
            scheme=s.mikrotik_scheme,
            verify_ssl=s.mikrotik_verify_ssl,
            timeout=s.mikrotik_timeout,
        )

    @staticmethod
    def _host(store) -> str | None:
        return getattr(store, "gateway_ip", None) or getattr(store, "mikrotik_dns", None)

    async def _purge_stale_sms(self, client: MikrotikLteClient) -> int:
        """Освободить место на SIM ДО отправки USSD — но только за счёт старья.

        Хранилище — 30 слотов, полный SIM молча блокирует приход той самой SMS,
        которую мы ждём. Однако чистить всё подряд нельзя: именно так на живом M16
        был удалён собственный ответ (группа ref=0xEF так и лежит без первой части).
        Поэтому сносим только суточное старьё, а если места всё равно нет — самые
        старые записи, пока не станет свободно.
        """
        decoded = _decode_inbox(await client.sms_inbox())
        if not decoded:
            return 0

        cutoff = self._now() - timedelta(days=1)
        stale = [
            (entry, sms)
            for entry, sms in decoded
            if sms.timestamp is not None and sms.timestamp < cutoff
        ]
        doomed = {entry[".id"] for entry, _ in stale if entry.get(".id")}

        # Если после сноса старья всё ещё тесно — добираем самыми старыми записями.
        remaining = [(e, s) for e, s in decoded if e.get(".id") not in doomed]
        if len(remaining) > _SIM_HEADROOM:
            datable = sorted(
                (p for p in remaining if p[1].timestamp is not None),
                key=lambda p: p[1].timestamp,
            )
            for entry, _ in datable[: len(remaining) - _SIM_KEEP]:
                if entry.get(".id"):
                    doomed.add(entry[".id"])

        if doomed:
            await client.sms_remove_many(sorted(doomed))
        return len(doomed)

    async def _collect_balance_sms(
        self, client: MikrotikLteClient, since: datetime
    ) -> tuple[BalanceSms | None, list[str]]:
        """Найти во входящих свежий ответ оператора с остатком интернета.

        Комплекта частей НЕ ждём: часть с «Internet: 35829мб» самодостаточна — в ней
        есть и число, и единица. Раньше код требовал все четыре части и на некомплекте
        (реальный случай ref=0xEF на M16) возвращал «нет данных», хотя баланс был на
        руках. Полный текст всё равно собираем — но только чтобы положить его в raw.
        """
        groups: dict[int | None, list[tuple[dict, DecodedSms]]] = {}
        for entry, sms in _decode_inbox(await client.sms_inbox()):
            if SENDER not in sms.sender.upper():
                continue
            # Время — как datetime. В legacy-коде timestamp'ы сравнивались строками,
            # из-за чего «feb» оказывался больше «dec» и бралась не та SMS. А без
            # фильтра свежести вчерашний остаток выдавался бы за сегодняшний.
            if sms.timestamp is not None and sms.timestamp < since:
                continue
            groups.setdefault(sms.concat_ref, []).append((entry, sms))

        def group_time(pair_list):
            stamps = [s.timestamp for _, s in pair_list if s.timestamp is not None]
            return max(stamps) if stamps else datetime.min.replace(tzinfo=UTC)

        # От свежей группы к старой: если оператор ответил дважды, берём последний ответ.
        for pairs in sorted(groups.values(), key=group_time, reverse=True):
            ids = [e[".id"] for e, _ in pairs if e.get(".id")]
            parts = [s for _, s in pairs]
            carrier = next(
                (s for s in parts if parse_internet_mb(s.text) is not None), None
            )
            if carrier is None:
                continue  # эта группа без строки Internet: — не наш ответ
            full = assemble_parts(parts)
            return (
                BalanceSms(
                    balance_mb=parse_internet_mb(carrier.text),
                    text=full or carrier.text,
                    complete=full is not None,
                    expires_at=parse_expires_at(full or carrier.text),
                ),
                ids,
            )
        return None, []

    async def get_balance(self, store) -> BalanceResult:
        host = self._host(store)
        if not host:
            return BalanceResult(
                balance=None, unsupported=True, raw={"error": "у магазина нет адреса роутера"}
            )

        client = self._client_factory(host)
        interface = getattr(store, "lte_interface", None) or "lte1"

        monitor = await client.lte_monitor(interface)
        imsi = monitor.get("imsi")
        operator = monitor.get("current-operator") or monitor.get("operator")

        # Оператора определяем по железу, а не по колонке isp (она про проводной канал).
        spec = resolve_operator(imsi=imsi, operator_name=operator)
        override = getattr(store, "balance_provider", None)
        if override != "uzmobile" and (spec is None or spec.key != "uzmobile"):
            return BalanceResult(
                balance=None,
                unsupported=True,
                sim_operator=spec.title if spec else operator,
                sim_imsi=imsi,
                raw={
                    "reason": "USSD-код остатка для этого оператора ещё не реализован",
                    "operator": spec.title if spec else operator,
                    "ussd_known": spec.ussd if spec else None,
                },
            )

        purged = await self._purge_stale_sms(client)
        started = self._now()
        ussd_output = await client.send_ussd(interface, UZMOBILE_USSD)

        # Первая часть приходит секунд за 25, но остальные заметно позже — на живом M16
        # ответ приезжал уже после трёхминутного окна. Поэтому ждём до пяти минут,
        # выходя сразу, как только баланс найден.
        delay = self._settings.balance_ussd_wait_seconds
        found: BalanceSms | None = None
        consumed: list[str] = []
        for _ in range(self._settings.balance_ussd_retries):
            await self._sleep(delay)
            found, consumed = await self._collect_balance_sms(
                client, started - timedelta(minutes=2)
            )
            if found is not None:
                break
            delay *= self._settings.balance_ussd_retry_backoff

        if consumed:
            # Удаляем ровно то, что прочитали, — чужое и недочитанное не трогаем.
            await client.sms_remove_many(consumed)

        if found is None:
            return BalanceResult(
                balance=None,
                sim_operator=spec.title if spec else operator,
                sim_imsi=imsi,
                raw={
                    "error": "SMS с остатком не пришла",
                    "ussd_output": ussd_output,
                    "purged_before": purged,
                    "waited_seconds": sum(
                        self._settings.balance_ussd_wait_seconds
                        * self._settings.balance_ussd_retry_backoff**i
                        for i in range(self._settings.balance_ussd_retries)
                    ),
                },
            )

        return BalanceResult(
            balance=found.balance_mb,
            unit="MB" if found.balance_mb is not None else None,
            sim_operator=spec.title if spec else operator,
            sim_imsi=imsi,
            raw={
                "text": found.text,
                "complete": found.complete,
                "sender": SENDER,
                "expires_at": found.expires_at,
                "ussd": UZMOBILE_USSD,
                "checked_at": started.isoformat(),
            },
        )
