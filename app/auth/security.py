"""Хеширование паролей и RBAC-зависимости FastAPI.

Пароли: пишем всегда bcrypt. Но пять пользователей приезжают из legacy-сайта
(Flask/Werkzeug) с хэшами `scrypt:32768:8:1$salt$hex`, которые bcrypt проверить не
может. Поэтому verify_password умеет обе схемы, а authenticate() после успешного
входа пересчитывает legacy-хэш в bcrypt (rehash-on-login) — ветка scrypt
самоликвидируется, когда все legacy-строки обновятся.
"""
from __future__ import annotations

import hashlib
import hmac

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User

_BCRYPT_MAX_BYTES = 72  # bcrypt не принимает пароль длиннее 72 байт
_SCRYPT_PREFIX = "scrypt:"
_SCRYPT_DKLEN = 64


def hash_password(password: str) -> str:
    payload = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(payload, bcrypt.gensalt()).decode("utf-8")


def _verify_werkzeug_scrypt(password: str, password_hash: str) -> bool:
    """Проверить legacy-хэш Werkzeug вида `scrypt:N:r:p$salt$hex`.

    hashlib.scrypt при n=32768 падает без maxmem — Werkzeug передаёт 132*n*r*p.
    Без этого верный пароль выглядел бы как неверный.
    """
    try:
        method, salt, hex_digest = password_hash.split("$", 2)
        _, n_str, r_str, p_str = method.split(":")
        n, r, p = int(n_str), int(r_str), int(p_str)
    except ValueError:
        return False
    try:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=n,
            r=r,
            p=p,
            maxmem=132 * n * r * p,
            dklen=_SCRYPT_DKLEN,
        )
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(derived.hex(), hex_digest)


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    if password_hash.startswith(_SCRYPT_PREFIX):
        return _verify_werkzeug_scrypt(password, password_hash)
    try:
        payload = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
        return bcrypt.checkpw(payload, password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True для legacy-хэшей: после успешного входа их надо пересчитать в bcrypt."""
    return password_hash.startswith(_SCRYPT_PREFIX)


async def get_current_user(
    request: Request, session: AsyncSession = Depends(get_session)
) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return await session.get(User, user_id)


async def require_user(user: User | None = Depends(get_current_user)) -> User:
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return user


def require_role(*roles: str):
    """Зависимость: пускает ТОЛЬКО перечисленные роли.

    Плоский allowlist без иерархии — как в legacy-сайте: admin не является
    неявно engineer, каждая ручка перечисляет свои роли явно.
    """

    async def dependency(user: User = Depends(require_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)
        return user

    return dependency
