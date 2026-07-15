"""Алерты: отправка в Telegram, дедупликация, авто-резолв, квитирование."""
from __future__ import annotations

from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, now_utc
from app.services.monitor import PROBLEM_STATUSES, StoreStatus


async def send_telegram_message(token: str, chat_id: str, text: str) -> bool:
    """Отправить сообщение в Telegram. Без токена/при ошибке — False."""
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, json={"chat_id": chat_id, "text": text})
            resp.raise_for_status()
            return True
    except httpx.HTTPError:
        return False


def make_telegram_notifier(token: str, chat_id: str):
    async def notifier(text: str) -> bool:
        return await send_telegram_message(token, chat_id, text)

    return notifier


def _format_message(s: StoreStatus) -> str:
    label = {"zero": "НУЛЕВОЙ", "low": "низкий"}.get(s.status, s.status)
    bal = "нет данных" if s.balance is None else f"{s.balance} {s.unit or ''}".strip()
    return f"⚠️ Магазин «{s.name}» ({s.code}): {label} остаток интернета ({bal})"


@dataclass
class AlertDispatchResult:
    sent: int = 0
    skipped: int = 0
    resolved: int = 0


async def _active_alert(session: AsyncSession, store_id: int) -> Alert | None:
    return (
        await session.execute(
            select(Alert).where(
                Alert.store_id == store_id, Alert.resolved_at.is_(None)
            )
        )
    ).scalar_one_or_none()


async def dispatch_alerts(
    session: AsyncSession, statuses: list[StoreStatus], notifier
) -> AlertDispatchResult:
    """Создать/дедуплицировать/зарезолвить алерты по текущим статусам магазинов."""
    result = AlertDispatchResult()
    for s in statuses:
        active = await _active_alert(session, s.store_id)
        if s.status in PROBLEM_STATUSES:
            if active is not None:
                result.skipped += 1
                continue
            alert = Alert(
                store_id=s.store_id,
                severity=s.status,
                message=_format_message(s),
            )
            session.add(alert)
            await notifier(alert.message)
            result.sent += 1
        else:
            if active is not None:
                active.resolved_at = now_utc()
                result.resolved += 1
    await session.commit()
    return result


async def acknowledge_alert(
    session: AsyncSession, alert_id: int, *, user_id: int
) -> Alert:
    alert = await session.get(Alert, alert_id)
    if alert is None:
        raise ValueError("Алерт не найден")
    alert.acknowledged_by = user_id
    await session.commit()
    return alert
