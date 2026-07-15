"""Журнал действий (только admin)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ROLE_ADMIN
from app.auth.security import require_role
from app.db import get_session
from app.models import User
from app.services import audit as audit_service

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("")
async def list_audit(
    action: str | None = None,
    actor: str | None = None,
    object_type: str | None = None,
    limit: int = 200,
    offset: int = 0,
    user: User = Depends(require_role(ROLE_ADMIN)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    entries = await audit_service.list_entries(
        session,
        action=action,
        actor=actor,
        object_type=object_type,
        limit=min(limit, 500),
        offset=offset,
    )
    return {
        "entries": [
            {
                "id": e.id,
                "at": e.at,
                "actor": e.actor_username,
                "action": e.action,
                "object_type": e.object_type,
                "object_id": e.object_id,
                "object_label": e.object_label,
                "details": e.details,
                "ip": e.ip,
            }
            for e in entries
        ],
        "actions": [
            audit_service.ACTION_LOGIN,
            audit_service.ACTION_USER_CREATE,
            audit_service.ACTION_USER_UPDATE,
            audit_service.ACTION_USER_RESET_PASSWORD,
            audit_service.ACTION_STORE_CREATE,
            audit_service.ACTION_STORE_UPDATE,
            audit_service.ACTION_STORE_DELETE,
            audit_service.ACTION_PASSWORD_REVEAL,
            audit_service.ACTION_BALANCE_CHECK,
        ],
    }
