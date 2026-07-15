"""Статусы пинга и страница «Офлайн кассы»."""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.security import require_user
from app.db import get_session
from app.models import PingStatus, Store, StoreDevice, User

router = APIRouter(prefix="/statuses", tags=["statuses"])

CASH_KINDS = ("cash1", "cash2")


def _etag(payload: dict) -> str:
    raw = json.dumps(payload, default=str, sort_keys=True).encode()
    return hashlib.md5(raw).hexdigest()  # noqa: S324 — не криптография, а кэш-ключ


async def _rows(session: AsyncSession) -> list[tuple[StoreDevice, Store]]:
    result = await session.execute(
        select(StoreDevice, Store)
        .join(Store, StoreDevice.store_id == Store.id)
        .options(selectinload(StoreDevice.ping_status))
        .where(StoreDevice.is_ping_target.is_(True))
    )
    return list(result.all())


@router.get("")
async def list_statuses(
    request: Request,
    response: Response,
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
):
    """Статусы всех ping-целей.

    С ETag: страницу опрашивают каждые 5 секунд, а данные меняются раз в минуту —
    без него это лишние сотни килобайт на каждого зрителя.
    """
    payload = {
        "statuses": [
            {
                "device_id": device.id,
                "store_id": store.id,
                "store_code": store.code,
                "kind": device.kind,
                "target": device.ip_address or device.dns_name,
                "online": device.ping_status.online if device.ping_status else None,
                "checked_at": device.ping_status.checked_at if device.ping_status else None,
                "last_online_at": (
                    device.ping_status.last_online_at if device.ping_status else None
                ),
            }
            for device, store in await _rows(session)
        ]
    }
    etag = _etag(payload)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED)
    response.headers["ETag"] = etag
    return payload


@router.get("/offline-cash")
async def offline_cash(
    user: User = Depends(require_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Только офлайн-кассы — как одноимённая страница legacy-сайта."""
    items = []
    for device, store in await _rows(session):
        if device.kind not in CASH_KINDS:
            continue
        ping = device.ping_status
        if ping is None or ping.online:
            continue
        items.append(
            {
                "store_id": store.id,
                "store_code": store.code,
                "store_name": store.name,
                "region": store.region,
                "mikrotik_dns": store.mikrotik_dns,
                "kind": device.kind,
                "target": device.ip_address or device.dns_name,
                "checked_at": ping.checked_at,
                # Людям нужно «офлайн с», а не «когда мы последний раз смотрели».
                "last_online_at": ping.last_online_at,
                "consecutive_failures": ping.consecutive_failures,
            }
        )
    items.sort(key=lambda i: (i["region"] or "", i["store_code"]))
    return {"offline": items}
