"""Реестр операторов, шифрование паролей, алерты, runner."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.crypto import CryptoError, PasswordCipher
from app.providers.balance import NullBalanceProvider
from app.providers.operators import OPERATORS, imsi_to_mcc_mnc, resolve_operator
from app.providers.registry import BalanceProviderRegistry, build_provider_registry
from app.schemas import BalanceResult


class TestOperators:
    def test_uzmobile_is_the_verified_one(self):
        verified = [o for o in OPERATORS if o.verified]
        assert [o.key for o in verified] == ["uzmobile"]
        assert verified[0].ussd == "*100*2#"

    def test_known_ussd_codes(self):
        codes = {o.key: o.ussd for o in OPERATORS}
        assert codes == {
            "uzmobile": "*100*2#",
            "beeline": "*103#",
            "ucell": "*107#",
            "mobiuz": "*102#",
        }

    @pytest.mark.parametrize(
        "imsi,expected",
        [
            ("434081234567890", "uzmobile"),
            ("434041234567890", "beeline"),
            ("434051234567890", "ucell"),
            ("434071234567890", "mobiuz"),
        ],
    )
    def test_resolve_by_imsi(self, imsi, expected):
        assert resolve_operator(imsi=imsi).key == expected

    def test_resolve_by_name_when_no_imsi(self):
        assert resolve_operator(operator_name="UZMOBILE").key == "uzmobile"
        assert resolve_operator(operator_name="Beeline UZ").key == "beeline"

    def test_uztelecom_name_maps_to_uzmobile(self):
        assert resolve_operator(operator_name="UzTelecom").key == "uzmobile"

    def test_unknown_returns_none(self):
        assert resolve_operator(imsi="99999999", operator_name="Нечто") is None

    def test_no_data_returns_none(self):
        assert resolve_operator() is None

    @pytest.mark.parametrize(
        "imsi,expected",
        [("434081234567890", "434-08"), ("43404", "434-04"), ("123", None), (None, None), ("", None)],
    )
    def test_imsi_parsing(self, imsi, expected):
        assert imsi_to_mcc_mnc(imsi) == expected

    def test_imsi_with_separators(self):
        assert imsi_to_mcc_mnc("434-08-1234567") == "434-08"


class TestRegistry:
    async def test_dispatches_to_known_operator(self):
        called = []

        class Spy(NullBalanceProvider):
            async def get_balance(self, store):
                called.append(store)
                return BalanceResult(balance=42.0)

        registry = BalanceProviderRegistry({"uzmobile": Spy()})
        store = SimpleNamespace(sim_imsi="434081234567890", sim_operator=None, balance_provider=None)
        assert (await registry.get_balance(store)).balance == 42.0
        assert len(called) == 1

    async def test_override_wins_over_detected_operator(self):
        class Uz(NullBalanceProvider):
            async def get_balance(self, store):
                return BalanceResult(balance=1.0)

        registry = BalanceProviderRegistry({"uzmobile": Uz()})
        # Определился бы Beeline, но админ вручную указал uzmobile.
        store = SimpleNamespace(
            sim_imsi="434041234567890", sim_operator=None, balance_provider="uzmobile"
        )
        assert (await registry.get_balance(store)).balance == 1.0

    async def test_unknown_operator_falls_back_to_uzmobile_to_ask_router(self):
        """Оператор заранее не известен — идём к роутеру спрашивать."""

        class Uz(NullBalanceProvider):
            async def get_balance(self, store):
                return BalanceResult(balance=None, unsupported=True)

        registry = BalanceProviderRegistry({"uzmobile": Uz()})
        store = SimpleNamespace(sim_imsi=None, sim_operator=None, balance_provider=None)
        assert (await registry.get_balance(store)).unsupported is True

    async def test_empty_registry_gives_unsupported(self):
        registry = BalanceProviderRegistry({})
        store = SimpleNamespace(sim_imsi=None, sim_operator=None, balance_provider=None)
        result = await registry.get_balance(store)
        assert result.unsupported is True

    def test_build_from_settings(self):
        registry = build_provider_registry(Settings())
        assert isinstance(registry, BalanceProviderRegistry)


class TestNullProvider:
    async def test_returns_unsupported_not_unknown(self):
        result = await NullBalanceProvider("причина").get_balance(object())
        assert result.unsupported is True
        assert result.balance is None
        assert result.raw["reason"] == "причина"


class TestCrypto:
    def test_roundtrip(self, cipher):
        assert cipher.decrypt(cipher.encrypt("пароль-роутера")) == "пароль-роутера"

    def test_ciphertext_differs_from_plaintext(self, cipher):
        assert b"\xd0\xbf" not in cipher.encrypt("пароль")

    def test_nondeterministic(self, cipher):
        """Fernet недетерминирован: одинаковые пароли дают разный шифротекст.

        Поэтому сравнивать магазины по шифротексту нельзя — только по расшифровке.
        """
        assert cipher.encrypt("x") != cipher.encrypt("x")

    def test_empty_token_gives_empty_string(self, cipher):
        assert cipher.decrypt(None) == ""
        assert cipher.decrypt(b"") == ""

    def test_encrypt_none_as_empty(self, cipher):
        assert cipher.decrypt(cipher.encrypt("")) == ""

    def test_wrong_key_raises(self):
        other = PasswordCipher(PasswordCipher.generate_key())
        token = other.encrypt("секрет")
        cipher = PasswordCipher(PasswordCipher.generate_key())
        with pytest.raises(CryptoError, match="расшифровать"):
            cipher.decrypt(token)

    def test_missing_key_raises(self):
        with pytest.raises(CryptoError, match="FERNET_KEY"):
            PasswordCipher("")

    def test_malformed_key_raises(self):
        with pytest.raises(CryptoError, match="Некорректный"):
            PasswordCipher("не-ключ")

    def test_generate_key_usable(self):
        cipher = PasswordCipher(PasswordCipher.generate_key())
        assert cipher.decrypt(cipher.encrypt("ок")) == "ок"
