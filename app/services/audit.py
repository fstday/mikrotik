"""Журнал действий: кто кого создал, кто раскрывал пароли, кто что менял.

В legacy-сайте аудита не было вообще: единственным следом было поле updated_by,
которое перезаписывалось при каждом сохранении. Теперь пишем событиями.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, User

# Действия, которые журналируем.
ACTION_LOGIN = "login"
ACTION_USER_CREATE = "user.create"
ACTION_USER_UPDATE = "user.update"
ACTION_USER_RESET_PASSWORD = "user.reset_password"
ACTION_STORE_CREATE = "store.create"
ACTION_STORE_UPDATE = "store.update"
ACTION_STORE_DELETE = "store.delete"
ACTION_PASSWORD_REVEAL = "store.password_reveal"
ACTION_BALANCE_CHECK = "balance.check"


async def record(
    session: AsyncSession,
    *,
    actor: User | None,
    action: str,
    object_type: str | None = None,
    object_id: int | None = None,
    object_label: str | None = None,
    details: dict | None = None,
    ip: str | None = None,
    commit: bool = True,
) -> AuditLog:
    """Записать событие. `details` не должен содержать секретов."""
    entry = AuditLog(
        actor_id=actor.id if actor else None,
        actor_username=actor.username if actor else "system",
        action=action,
        object_type=object_type,
        object_id=object_id,
        object_label=object_label,
        details=details,
        ip=ip,
    )
    session.add(entry)
    if commit:
        await session.commit()
        await session.refresh(entry)
    return entry


async def list_entries(
    session: AsyncSession,
    *,
    action: str | None = None,
    actor: str | None = None,
    object_type: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[AuditLog]:
    query = select(AuditLog).order_by(AuditLog.at.desc())
    if action:
        query = query.where(AuditLog.action == action)
    if actor:
        query = query.where(AuditLog.actor_username == actor)
    if object_type:
        query = query.where(AuditLog.object_type == object_type)
    query = query.limit(limit).offset(offset)
    return list((await session.execute(query)).scalars().all())


def diff_fields(before: dict, after: dict) -> dict:
    """Какие поля изменились: {поле: [было, стало]}. Секреты сюда попадать не должны."""
    changed: dict[str, list] = {}
    for key, new_value in after.items():
        old_value = before.get(key)
        if old_value != new_value:
            changed[key] = [old_value, new_value]
    return changed
