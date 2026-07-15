"""Алерты по балансу."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CAN_EDIT_STORES, csrf_guard
from app.auth.security import require_role, require_user
from app.db import get_session
from app.models import User
from app.services.alerts import acknowledge_alert
from app.services.reports import active_alerts

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("")
async def list_alerts(
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    items = await active_alerts(session)
    return {
        "alerts": [
            {
                "id": a.id,
                "store_code": a.store.code,
                "store_name": a.store.name,
                "severity": a.severity,
                "message": a.message,
                "sent_at": a.sent_at,
                "acknowledged": a.acknowledged_by is not None,
            }
            for a in items
        ]
    }


@router.post("/{alert_id}/ack", dependencies=[Depends(csrf_guard)])
async def ack(
    alert_id: int,
    user: User = Depends(require_role(*CAN_EDIT_STORES)),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await acknowledge_alert(session, alert_id, user_id=user.id)
    return {"ok": True}
