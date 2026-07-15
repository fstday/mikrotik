"""Шифрование паролей роутеров магазинов (Fernet).

Пароли принадлежат клиенту и нужны людям (их вводят руками в WinBox), поэтому мы их
храним. Интеграция баланса ими не пользуется — у неё отдельный общий сервисный кред.

Честная оценка: ключ лежит в env рядом с приложением, поэтому шифрование защищает
только от чтения дампа БД, но не от того, у кого есть шелл на сервере. Реальный
контроль здесь — журнал аудита (кто и когда раскрывал пароль).
"""
from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class CryptoError(RuntimeError):
    pass


class PasswordCipher:
    def __init__(self, key: str) -> None:
        if not key:
            raise CryptoError("FERNET_KEY не задан — пароли магазинов зашифровать нечем")
        try:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        except (ValueError, TypeError) as exc:
            raise CryptoError(f"Некорректный FERNET_KEY: {exc}") from exc

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt((plaintext or "").encode("utf-8"))

    def decrypt(self, token: bytes | None) -> str:
        if not token:
            return ""
        try:
            return self._fernet.decrypt(bytes(token)).decode("utf-8")
        except (InvalidToken, TypeError) as exc:
            raise CryptoError("Не удалось расшифровать пароль (не тот ключ?)") from exc

    @staticmethod
    def generate_key() -> str:
        return Fernet.generate_key().decode()
