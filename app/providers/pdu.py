"""Декодер входящих SMS-PDU (SMS-DELIVER, 3GPP TS 23.040).

Зачем свой декодер: поле `message` в `/rest/tool/sms/inbox` у RouterOS отдаёт кириллицу
знаками `?` — настоящий текст есть только в поле `pdu`. Балансовая SMS оператора
приходит четырьмя частями в UCS2, так что нужны и склейка по UDH, и распаковка GSM-7
(имя отправителя `UZTELECOM` упаковано семибитно даже в UCS2-сообщении).

Чистые функции без I/O — тестируются на реальных PDU из tests/fixtures/pdu_samples.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

# Базовая таблица GSM 03.38 (7-битный алфавит).
_GSM7_BASIC = (
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
# Расширенная таблица (после escape 0x1B).
_GSM7_EXT = {
    0x0A: "\f", 0x14: "^", 0x28: "{", 0x29: "}", 0x2F: "\\",
    0x3C: "[", 0x3D: "~", 0x3E: "]", 0x40: "|", 0x65: "€",
}
_ESCAPE = 0x1B

_DCS_GSM7 = 0x00
_DCS_UCS2 = 0x08


@dataclass(frozen=True)
class DecodedSms:
    """Одна декодированная SMS (одна часть, если сообщение многочастное)."""

    sender: str
    text: str
    dcs: int
    timestamp: datetime | None
    concat_ref: int | None = None
    concat_total: int | None = None
    concat_seq: int | None = None
    raw_pdu: str = ""

    @property
    def is_multipart(self) -> bool:
        return self.concat_total is not None and self.concat_total > 1


def gsm7_unpack(data: bytes, septet_count: int, *, skip_septets: int = 0) -> str:
    """Распаковать 7-битные септеты в текст (GSM 03.38)."""
    septets: list[int] = []
    carry = 0
    carry_bits = 0
    for byte in data:
        septets.append(((byte << carry_bits) | carry) & 0x7F)
        carry = byte >> (7 - carry_bits)
        carry_bits += 1
        if carry_bits == 7:
            septets.append(carry & 0x7F)
            carry = 0
            carry_bits = 0
        if len(septets) >= septet_count:
            break
    septets = septets[skip_septets:septet_count]

    out: list[str] = []
    escaped = False
    for value in septets:
        if escaped:
            out.append(_GSM7_EXT.get(value, _GSM7_BASIC[value]))
            escaped = False
        elif value == _ESCAPE:
            escaped = True
        else:
            out.append(_GSM7_BASIC[value])
    return "".join(out)


def _decode_semi_octets(data: bytes) -> str:
    digits: list[str] = []
    for byte in data:
        digits.append(f"{byte & 0x0F:X}")
        digits.append(f"{byte >> 4:X}")
    return "".join(digits)


def _decode_address(data: bytes, pos: int) -> tuple[str, int]:
    """Разобрать поле адреса (TP-OA). Возвращает (адрес, новая позиция)."""
    addr_len = data[pos]  # длина в полуоктетах (или септетах для алфавитного)
    pos += 1
    toa = data[pos]
    pos += 1
    n_bytes = (addr_len + 1) // 2
    raw = data[pos : pos + n_bytes]
    pos += n_bytes

    if (toa & 0x70) == 0x50:  # алфавитный адрес — упакован GSM-7
        septets = (addr_len * 4) // 7
        return gsm7_unpack(raw, septets), pos

    digits = _decode_semi_octets(raw)[:addr_len].replace("F", "")
    prefix = "+" if (toa & 0x70) == 0x10 else ""
    return prefix + digits, pos


def _decode_scts(data: bytes) -> datetime | None:
    """Разобрать штамп времени SMSC (7 байт, полуоктеты + зона в четвертях часа)."""
    try:
        raw = _decode_semi_octets(data)
        year = 2000 + int(raw[0:2])
        month, day = int(raw[2:4]), int(raw[4:6])
        hour, minute, second = int(raw[6:8]), int(raw[8:10]), int(raw[10:12])
        tz_byte = data[6]
        quarters = int(f"{tz_byte & 0x0F:X}{tz_byte >> 4 & 0x07:X}")
        offset = timedelta(minutes=15 * quarters)
        if tz_byte & 0x08:  # знак зоны — в бите 3 старшего полуоктета
            offset = -offset
        return datetime(
            year, month, day, hour, minute, second, tzinfo=timezone(offset)
        )
    except (ValueError, IndexError):
        return None


def _parse_udh(udh: bytes) -> tuple[int | None, int | None, int | None]:
    """Найти в UDH заголовок сборки: IEI 0x00 (8-битный ref) или 0x08 (16-битный)."""
    ref = total = seq = None
    i = 0
    while i + 1 < len(udh):
        iei, ie_len = udh[i], udh[i + 1]
        payload = udh[i + 2 : i + 2 + ie_len]
        if iei == 0x00 and ie_len == 3:
            ref, total, seq = payload[0], payload[1], payload[2]
        elif iei == 0x08 and ie_len == 4:
            ref = (payload[0] << 8) | payload[1]
            total, seq = payload[2], payload[3]
        i += 2 + ie_len
    return ref, total, seq


def decode_pdu(pdu_hex: str) -> DecodedSms:
    """Декодировать входящий SMS-DELIVER PDU.

    Терпим к мусору RouterOS: хвосты вида `\\r\\n+MMSG: 1, 1` и пробелы отбрасываются.
    """
    cleaned = pdu_hex.strip().split()[0].strip() if pdu_hex.strip() else ""
    try:
        data = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValueError(f"Некорректный hex PDU: {exc}") from exc

    try:
        pos = 0
        smsc_len = data[pos]
        pos += 1 + smsc_len
        first_octet = data[pos]
        pos += 1
        has_udh = bool(first_octet & 0x40)

        sender, pos = _decode_address(data, pos)
        pos += 1  # TP-PID
        dcs = data[pos]
        pos += 1
        timestamp = _decode_scts(data[pos : pos + 7])
        pos += 7
        udl = data[pos]
        pos += 1
        ud = data[pos:]
        if not ud and udl:
            raise ValueError("PDU обрывается на user data")
    except IndexError as exc:
        raise ValueError("PDU короче обязательных полей") from exc

    ref = total = seq = None
    udh_len = 0
    if has_udh:
        udh_len = ud[0]
        ref, total, seq = _parse_udh(ud[1 : 1 + udh_len])

    if dcs == _DCS_UCS2 or (dcs & 0x0C) == 0x08:
        text = ud[1 + udh_len :].decode("utf-16-be", errors="replace") if has_udh else ud.decode("utf-16-be", errors="replace")
    else:
        # GSM-7: UDH занимает целое число септетов, их надо пропустить.
        skip = ((udh_len + 1) * 8 + 6) // 7 if has_udh else 0
        text = gsm7_unpack(ud, udl, skip_septets=skip)

    return DecodedSms(
        sender=sender,
        text=text,
        dcs=dcs,
        timestamp=timestamp,
        concat_ref=ref,
        concat_total=total,
        concat_seq=seq,
        raw_pdu=cleaned,
    )


def assemble_parts(parts: list[DecodedSms]) -> str | None:
    """Склеить части одного сообщения. None — если какой-то части не хватает.

    Потеря части не должна ронять проверку: лучше «нет данных», чем обрезанный текст,
    в котором остаток интернета может оказаться разорван пополам.
    """
    if not parts:
        return None
    if len(parts) == 1 and not parts[0].is_multipart:
        return parts[0].text

    by_seq: dict[int, DecodedSms] = {}
    total = None
    for part in parts:
        if part.concat_seq is None:
            continue
        by_seq[part.concat_seq] = part
        total = part.concat_total
    if total is None:
        return None
    if set(by_seq) != set(range(1, total + 1)):
        return None
    return "".join(by_seq[i].text for i in range(1, total + 1))
