"""Декодер SMS-PDU. Эталон — реальные PDU с прод-роутера M16 (10.1.0.1)."""
from __future__ import annotations

import pytest

from app.providers.pdu import (
    DecodedSms,
    assemble_parts,
    decode_pdu,
    gsm7_unpack,
)
from tests.fixtures.pdu_samples import (
    AD_SMS_GSM7_PDU,
    AD_SMS_GSM7_SENDER,
    AD_SMS_GSM7_TEXT,
    BALANCE_SMS_CONCAT_REF,
    BALANCE_SMS_PARTS,
    BALANCE_SMS_SENDER,
    BALANCE_SMS_TEXT,
    BALANCE_SMS_TOTAL_PARTS,
)


class TestRealBalanceSms:
    """Главный тест проекта: 4 реальные части обязаны собраться в точный текст."""

    def test_assembles_to_exact_text(self):
        parts = [decode_pdu(p) for p in BALANCE_SMS_PARTS]
        assert assemble_parts(parts) == BALANCE_SMS_TEXT

    def test_sender_decoded_from_pdu(self):
        # Отправитель упакован GSM-7 в поле адреса — без распаковки его не прочитать.
        for raw in BALANCE_SMS_PARTS:
            assert decode_pdu(raw).sender == BALANCE_SMS_SENDER

    def test_concat_header_parsed(self):
        for seq, raw in enumerate(BALANCE_SMS_PARTS, start=1):
            sms = decode_pdu(raw)
            assert sms.concat_ref == BALANCE_SMS_CONCAT_REF
            assert sms.concat_total == BALANCE_SMS_TOTAL_PARTS
            assert sms.concat_seq == seq

    def test_is_ucs2(self):
        assert decode_pdu(BALANCE_SMS_PARTS[0]).dcs == 0x08

    def test_timestamp_parsed(self):
        sms = decode_pdu(BALANCE_SMS_PARTS[0])
        assert sms.timestamp is not None
        assert sms.timestamp.year == 2026

    def test_parts_out_of_order_still_assemble(self):
        shuffled = [BALANCE_SMS_PARTS[i] for i in (2, 0, 3, 1)]
        parts = [decode_pdu(p) for p in shuffled]
        assert assemble_parts(parts) == BALANCE_SMS_TEXT

    def test_duplicate_part_ignored(self):
        parts = [decode_pdu(p) for p in [*BALANCE_SMS_PARTS, BALANCE_SMS_PARTS[1]]]
        assert assemble_parts(parts) == BALANCE_SMS_TEXT

    def test_missing_part_returns_none_not_crash(self):
        parts = [decode_pdu(p) for p in BALANCE_SMS_PARTS[:3]]
        assert assemble_parts(parts) is None

    def test_empty_list_returns_none(self):
        assert assemble_parts([]) is None


class TestGsm7:
    def test_real_ad_sms_decoded(self):
        sms = decode_pdu(AD_SMS_GSM7_PDU)
        assert sms.text == AD_SMS_GSM7_TEXT
        assert sms.sender == AD_SMS_GSM7_SENDER
        assert sms.dcs == 0x00

    def test_single_part_has_no_concat(self):
        sms = decode_pdu(AD_SMS_GSM7_PDU)
        assert sms.concat_ref is None
        assert sms.concat_total is None

    def test_single_part_assembles_to_itself(self):
        assert assemble_parts([decode_pdu(AD_SMS_GSM7_PDU)]) == AD_SMS_GSM7_TEXT

    def test_unpack_septets_basic(self):
        # "hellohello" в GSM-7: классический вектор
        assert gsm7_unpack(bytes.fromhex("E8329BFD4697D9EC37"), 10) == "hellohello"

    def test_unpack_handles_extension_table(self):
        # Септеты 0x1B (escape) + 0x65 ('€'), упакованные: 0x1B|(0x65&1)<<7, 0x65>>1.
        assert gsm7_unpack(bytes([0x9B, 0x32]), 2) == "€"


class TestTolerance:
    def test_trailing_at_chat_noise_ignored(self):
        """RouterOS иногда приклеивает к pdu хвост вида '\\r\\n+MMSG: 1, 1'."""
        noisy = BALANCE_SMS_PARTS[0] + "\r\n\r\n+MMSG: 1, 1"
        assert decode_pdu(noisy).concat_seq == 1

    def test_whitespace_tolerated(self):
        assert decode_pdu(f"  {BALANCE_SMS_PARTS[0]}  ").concat_seq == 1

    def test_garbage_raises_value_error(self):
        with pytest.raises(ValueError):
            decode_pdu("не-hex-вовсе")

    def test_truncated_pdu_raises_value_error(self):
        with pytest.raises(ValueError):
            decode_pdu("0791")

    def test_16bit_concat_ref_supported(self):
        """UDH IEI 0x08 — 16-битный ref сборки. Операторы им пользуются."""
        sms = decode_pdu(_build_ucs2_pdu_with_16bit_udh("Тест", ref=0xBEEF, total=2, seq=1))
        assert sms.concat_ref == 0xBEEF
        assert sms.concat_total == 2
        assert sms.concat_seq == 1
        assert sms.text == "Тест"


def _build_ucs2_pdu_with_16bit_udh(text: str, *, ref: int, total: int, seq: int) -> str:
    """Собрать SMS-DELIVER PDU c UCS2 и 16-битным concat-заголовком."""
    smsc = "00"  # длина SMSC = 0
    fo = "44"  # SMS-DELIVER + UDHI
    # Алфавитный адрес: длина 6 полуоктетов, TOA=D0, 3 байта упакованных септетов.
    oa = "06D0D432BB"
    pid = "00"
    dcs = "08"
    scts = "62704171200402"
    udh = bytes([0x06, 0x08, 0x04, (ref >> 8) & 0xFF, ref & 0xFF, total, seq])
    body = text.encode("utf-16-be")
    ud = udh + body
    udl = f"{len(ud):02X}"
    return smsc + fo + oa + pid + dcs + scts + udl + ud.hex().upper()


class TestDecodedSms:
    def test_exposes_raw_pdu(self):
        sms = decode_pdu(BALANCE_SMS_PARTS[0])
        assert isinstance(sms, DecodedSms)
        assert sms.raw_pdu.startswith("0791")
