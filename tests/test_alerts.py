"""Алерты: отправка, дедупликация, авто-резолв, квитирование, runner."""
from __future__ import annotations

import httpx
import pytest
import respx
from sqlalchemy import select

from app.models import Alert
from app.services.alerts import (
    acknowledge_alert,
    dispatch_alerts,
    make_telegram_notifier,
    send_telegram_message,
)
from app.services.monitor import StoreStatus


def make_status(store_id: int, status: str, balance=None) -> StoreStatus:
    return StoreStatus(
        store_id=store_id, code="M16", name="Olma M16", status=status,
        balance=balance, unit="MB",
    )


class Notifier:
    def __init__(self):
        self.sent: list[str] = []

    async def __call__(self, text: str) -> bool:
        self.sent.append(text)
        return True


class TestDispatch:
    async def test_creates_alert_for_zero(self, db_session, store):
        notifier = Notifier()
        result = await dispatch_alerts(
            db_session, [make_status(store.id, "zero", 0)], notifier
        )
        assert result.sent == 1
        alert = (await db_session.execute(select(Alert))).scalar_one()
        assert alert.severity == "zero"
        assert "M16" in notifier.sent[0]

    async def test_message_includes_balance_and_unit(self, db_session, store):
        notifier = Notifier()
        await dispatch_alerts(db_session, [make_status(store.id, "low", 120.0)], notifier)
        assert "120.0 MB" in notifier.sent[0]

    async def test_deduplicates_active_alert(self, db_session, store):
        notifier = Notifier()
        await dispatch_alerts(db_session, [make_status(store.id, "low", 1)], notifier)
        result = await dispatch_alerts(
            db_session, [make_status(store.id, "low", 1)], notifier
        )
        assert result.sent == 0
        assert result.skipped == 1
        assert len(notifier.sent) == 1

    async def test_auto_resolves_when_ok(self, db_session, store):
        notifier = Notifier()
        await dispatch_alerts(db_session, [make_status(store.id, "zero", 0)], notifier)
        result = await dispatch_alerts(
            db_session, [make_status(store.id, "ok", 9000)], notifier
        )
        assert result.resolved == 1
        alert = (await db_session.execute(select(Alert))).scalar_one()
        assert alert.resolved_at is not None

    async def test_unsupported_does_not_alert(self, db_session, store):
        """«Не поддерживается» — не проблема, а честный статус."""
        notifier = Notifier()
        result = await dispatch_alerts(
            db_session, [make_status(store.id, "unsupported")], notifier
        )
        assert result.sent == 0
        assert notifier.sent == []

    async def test_unknown_does_not_alert(self, db_session, store):
        notifier = Notifier()
        result = await dispatch_alerts(db_session, [make_status(store.id, "unknown")], notifier)
        assert result.sent == 0


class TestAcknowledge:
    async def test_ack_sets_user(self, db_session, store):
        alert = Alert(store_id=store.id, severity="low", message="мало")
        db_session.add(alert)
        await db_session.commit()
        await acknowledge_alert(db_session, alert.id, user_id=7)
        assert alert.acknowledged_by == 7

    async def test_unknown_alert_raises(self, db_session):
        with pytest.raises(ValueError, match="не найден"):
            await acknowledge_alert(db_session, 999, user_id=1)


class TestTelegram:
    async def test_no_token_returns_false(self):
        assert await send_telegram_message("", "chat", "text") is False

    async def test_no_chat_returns_false(self):
        assert await send_telegram_message("token", "", "text") is False

    @respx.mock
    async def test_sends(self):
        route = respx.post("https://api.telegram.org/bottoken/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        assert await send_telegram_message("token", "chat", "привет") is True
        assert route.called

    @respx.mock
    async def test_http_error_returns_false(self):
        respx.post("https://api.telegram.org/bottoken/sendMessage").mock(
            return_value=httpx.Response(500)
        )
        assert await send_telegram_message("token", "chat", "текст") is False

    @respx.mock
    async def test_network_error_returns_false(self):
        respx.post("https://api.telegram.org/bottoken/sendMessage").mock(
            side_effect=httpx.ConnectError("нет сети")
        )
        assert await send_telegram_message("token", "chat", "текст") is False

    @respx.mock
    async def test_notifier_factory(self):
        respx.post("https://api.telegram.org/bott/sendMessage").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )
        notifier = make_telegram_notifier("t", "c")
        assert await notifier("сообщение") is True


class TestRunner:
    async def test_run_check_persists_and_alerts(self, db_session, store, settings):
        from app.providers.balance import BalanceProvider
        from app.schemas import BalanceResult
        from app.services.runner import run_check

        class Stub(BalanceProvider):
            async def get_balance(self, s):
                return BalanceResult(balance=0.0, unit="MB")

        notifier = Notifier()
        result = await run_check(
            db_session, settings=settings, provider=Stub(), notifier=notifier
        )
        assert result.stores_total == 1
        assert result.problem_store_ids == ["M16"]
        assert len(notifier.sent) == 1

    async def test_run_check_filters_by_ids(self, db_session, store, settings):
        from app.providers.balance import NullBalanceProvider
        from app.services.runner import run_check

        result = await run_check(
            db_session,
            store_ids=[],
            settings=settings,
            provider=NullBalanceProvider(),
            notifier=Notifier(),
        )
        assert result.stores_total == 0

    def test_build_provider_from_settings(self, settings):
        from app.providers.registry import BalanceProviderRegistry
        from app.services.runner import build_balance_provider

        assert isinstance(build_balance_provider(settings), BalanceProviderRegistry)
