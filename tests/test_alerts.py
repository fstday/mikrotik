"""Этап 8 (TDD): Telegram-отправка, дедупликация алертов, авто-резолв, квитирование."""
import httpx
import respx
from sqlalchemy import select

from app.models import Alert, Store
from app.services.alerts import (
    acknowledge_alert,
    dispatch_alerts,
    send_telegram_message,
)
from app.services.monitor import StoreStatus


# --- send_telegram_message ----------------------------------------------------

@respx.mock
async def test_send_telegram_message_success():
    route = respx.post("https://api.telegram.org/botTOKEN/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    ok = await send_telegram_message("TOKEN", "123", "Привет")
    assert ok is True
    assert route.called
    sent = route.calls.last.request
    assert b"123" in sent.content  # chat_id в теле


@respx.mock
async def test_send_telegram_message_handles_error():
    respx.post("https://api.telegram.org/botTOKEN/sendMessage").mock(
        return_value=httpx.Response(500)
    )
    assert await send_telegram_message("TOKEN", "123", "x") is False


async def test_send_telegram_message_noop_without_token():
    # без токена — тихо не отправляем
    assert await send_telegram_message("", "123", "x") is False


# --- dispatch_alerts ----------------------------------------------------------

class FakeNotifier:
    def __init__(self):
        self.messages: list[str] = []

    async def __call__(self, text: str) -> bool:
        self.messages.append(text)
        return True


async def _store(session, mid="OLMA-001", name="Olma Test") -> Store:
    s = Store(mikrotik_id=mid, name=name, is_active=True)
    session.add(s)
    await session.commit()
    await session.refresh(s)
    return s


async def test_dispatch_creates_alert_and_notifies(db_session):
    store = await _store(db_session)
    notifier = FakeNotifier()
    statuses = [StoreStatus(store.id, store.mikrotik_id, store.name, "zero", 0.0)]

    result = await dispatch_alerts(db_session, statuses, notifier)

    assert result.sent == 1
    assert len(notifier.messages) == 1
    assert "Olma Test" in notifier.messages[0]
    alert = (await db_session.execute(select(Alert))).scalar_one()
    assert alert.severity == "zero"
    assert alert.resolved_at is None


async def test_dispatch_deduplicates_active_alert(db_session):
    store = await _store(db_session)
    notifier = FakeNotifier()
    statuses = [StoreStatus(store.id, store.mikrotik_id, store.name, "low", 2.0)]

    await dispatch_alerts(db_session, statuses, notifier)
    result2 = await dispatch_alerts(db_session, statuses, notifier)  # повтор

    assert result2.sent == 0
    assert result2.skipped == 1
    assert len(notifier.messages) == 1  # второй раз не слали
    alerts = (await db_session.execute(select(Alert))).scalars().all()
    assert len(alerts) == 1  # дубля нет


async def test_dispatch_resolves_alert_on_recovery(db_session):
    store = await _store(db_session)
    notifier = FakeNotifier()

    await dispatch_alerts(
        db_session, [StoreStatus(store.id, store.mikrotik_id, store.name, "zero")], notifier
    )
    # баланс восстановился → ok
    result = await dispatch_alerts(
        db_session, [StoreStatus(store.id, store.mikrotik_id, store.name, "ok", 100.0)], notifier
    )

    assert result.resolved == 1
    alert = (await db_session.execute(select(Alert))).scalar_one()
    assert alert.resolved_at is not None


async def test_acknowledge_alert(db_session):
    store = await _store(db_session)
    notifier = FakeNotifier()
    await dispatch_alerts(
        db_session, [StoreStatus(store.id, store.mikrotik_id, store.name, "low")], notifier
    )
    alert = (await db_session.execute(select(Alert))).scalar_one()

    await acknowledge_alert(db_session, alert.id, user_id=42)
    await db_session.refresh(alert)
    assert alert.acknowledged_by == 42
