"""Хеширование паролей: bcrypt + совместимость с legacy scrypt (Werkzeug)."""
from __future__ import annotations

import hashlib
import os

import pytest

from app.auth.security import hash_password, needs_rehash, verify_password


def make_werkzeug_scrypt_hash(password: str, *, n: int = 32768, r: int = 8, p: int = 1) -> str:
    """Хэш в точном формате Werkzeug `scrypt:N:r:p$salt$hex`.

    Реальных паролей legacy-юзеров мы не знаем, поэтому проверяем контракт формата.
    """
    salt = "abcdefghijklmnop"
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=n,
        r=r,
        p=p,
        maxmem=132 * n * r * p,  # без этого hashlib.scrypt падает
        dklen=64,
    )
    return f"scrypt:{n}:{r}:{p}${salt}${derived.hex()}"


class TestBcrypt:
    def test_hash_and_verify_roundtrip(self):
        h = hash_password("s3cret")
        assert verify_password("s3cret", h)

    def test_wrong_password_rejected(self):
        assert not verify_password("wrong", hash_password("s3cret"))

    def test_long_password_truncated_to_72_bytes(self):
        # bcrypt не принимает больше 72 байт — не должно падать
        h = hash_password("x" * 200)
        assert verify_password("x" * 200, h)

    def test_garbage_hash_returns_false_not_raises(self):
        assert not verify_password("any", "не-хэш-вовсе")


class TestLegacyScrypt:
    """Пять legacy-юзеров приезжают с Werkzeug-хэшами scrypt:32768:8:1."""

    def test_verifies_legacy_scrypt_hash(self):
        h = make_werkzeug_scrypt_hash("СМЕНИТЬ_ПАРОЛЬ")
        assert verify_password("СМЕНИТЬ_ПАРОЛЬ", h)

    def test_rejects_wrong_password_against_scrypt(self):
        h = make_werkzeug_scrypt_hash("правильный")
        assert not verify_password("неправильный", h)

    def test_scrypt_does_not_blow_up_on_memory_limit(self):
        """hashlib.scrypt(n=32768) падает без maxmem — и это выглядит как «неверный пароль».

        Тест ловит именно эту ловушку: верный пароль обязан пройти.
        """
        h = make_werkzeug_scrypt_hash("пароль")
        assert verify_password("пароль", h) is True

    def test_malformed_scrypt_hash_rejected(self):
        assert not verify_password("x", "scrypt:32768:8:1$недостаточно-полей")

    def test_scrypt_with_nonnumeric_params_rejected(self):
        assert not verify_password("x", "scrypt:abc:8:1$salt$00ff")

    def test_unknown_algorithm_prefix_rejected(self):
        assert not verify_password("x", "argon2:whatever$salt$hash")


class TestNeedsRehash:
    """После успешного входа legacy-хэш пересчитывается в bcrypt."""

    def test_legacy_scrypt_needs_rehash(self):
        assert needs_rehash(make_werkzeug_scrypt_hash("x")) is True

    def test_bcrypt_does_not_need_rehash(self):
        assert needs_rehash(hash_password("x")) is False
