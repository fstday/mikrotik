"""Общие зависимости API: конфиг, шифр паролей, защита от CSRF, клиентский IP."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status

from app.config import Settings, get_settings
from app.crypto import CryptoError, PasswordCipher

# Роли портированы из legacy-сайта. Списки — плоские, без иерархии:
# admin НЕ является неявно engineer, каждая ручка перечисляет свои роли явно.
ROLE_ADMIN = "admin"
ROLE_ENGINEER = "engineer"
ROLE_LINE1 = "line1"
ALL_ROLES = (ROLE_ADMIN, ROLE_ENGINEER, ROLE_LINE1)
CAN_EDIT_STORES = (ROLE_ADMIN, ROLE_ENGINEER)


def get_config() -> Settings:
    return get_settings()


def get_cipher(settings: Settings = Depends(get_config)) -> PasswordCipher:
    try:
        return PasswordCipher(settings.fernet_key)
    except CryptoError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


async def csrf_guard(request: Request) -> None:
    """Защита от CSRF для мутирующих запросов.

    Сессия живёт в cookie (SameSite=Lax), поэтому кросс-сайтовый POST браузер и так
    не отправит. Обязательный кастомный заголовок закрывает остаток: поставить его
    может только наш же XHR, для которого действует same-origin.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.headers.get("x-requested-with") != "XMLHttpRequest":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Требуется заголовок X-Requested-With: XMLHttpRequest",
        )
