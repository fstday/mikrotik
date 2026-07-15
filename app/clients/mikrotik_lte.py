"""LTE-операции RouterOS через REST: AT-команды, SMS-инбокс, состояние модема.

Все пути проверены на живом роутере (Chateau D53G, RouterOS 7.22.3, магазин M16).
"""
from __future__ import annotations

from app.clients.mikrotik import MikrotikRestClient


class MikrotikLteClient(MikrotikRestClient):
    async def lte_interfaces(self) -> list[dict]:
        return list(await self.get("interface/lte") or [])

    async def lte_monitor(self, interface: str) -> dict:
        """`/interface lte monitor` — отдаёт оператора, IMSI, ICCID, сигнал.

        Работает, несмотря на косметическое предупреждение «AT channel timeout»
        в логах роутера.
        """
        result = await self.post(
            "interface/lte/monitor", {"numbers": interface, "once": "true"}
        )
        if isinstance(result, list):
            return result[0] if result else {}
        return result or {}

    async def at_chat(self, interface: str, command: str) -> str:
        """Выполнить AT-команду на модеме. Возвращает поле output как есть."""
        result = await self.post(
            "interface/lte/at-chat", {"number": interface, "input": command}
        )
        if isinstance(result, list):
            result = result[0] if result else {}
        return (result or {}).get("output", "")

    async def send_ussd(self, interface: str, code: str) -> str:
        return await self.at_chat(interface, f'AT+CUSD=1,"{code}",15')

    async def sms_inbox(self) -> list[dict]:
        """Входящие SMS. Внимание: поле `message` ломает кириллицу — читать `pdu`."""
        return list(await self.get("tool/sms/inbox") or [])

    async def sms_settings(self) -> dict:
        result = await self.get("tool/sms")
        if isinstance(result, list):
            return result[0] if result else {}
        return result or {}

    async def sms_remove(self, message_id: str) -> None:
        await self.delete(f"tool/sms/inbox/{message_id}")

    async def sms_remove_many(self, message_ids: list[str]) -> int:
        removed = 0
        for message_id in message_ids:
            await self.sms_remove(message_id)
            removed += 1
        return removed
