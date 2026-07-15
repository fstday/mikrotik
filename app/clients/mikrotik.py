"""Клиент Mikrotik REST API: получение списка активных магазинов."""
from __future__ import annotations

import httpx

from app.schemas import StoreInfo


class MikrotikError(RuntimeError):
    """Ошибка обращения к Mikrotik REST API."""


def parse_comment(comment: str | None) -> dict[str, str]:
    """Разобрать поле comment вида `id=OLMA-001;name=...;sim=...;lte=lte1`."""
    result: dict[str, str] = {}
    if not comment:
        return result
    for pair in comment.split(";"):
        if "=" not in pair:
            continue
        key, value = pair.split("=", 1)
        key, value = key.strip(), value.strip()
        if key:
            result[key] = value
    return result


def _is_disabled(entry: dict) -> bool:
    return str(entry.get("disabled", "false")).lower() == "true"


class MikrotikClient:
    def __init__(
        self,
        base_url: str,
        user: str,
        password: str,
        *,
        verify_ssl: bool = False,
        address_list: str = "olma-stores",
        timeout: float = 10.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._auth = (user, password)
        self._verify_ssl = verify_ssl
        self._address_list = address_list
        self._timeout = timeout

    async def _get(self, path: str, params: dict | None = None) -> list | dict:
        url = f"{self._base_url}/rest/{path.lstrip('/')}"
        try:
            async with httpx.AsyncClient(
                auth=self._auth, verify=self._verify_ssl, timeout=self._timeout
            ) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPStatusError as exc:
            raise MikrotikError(
                f"Mikrotik вернул {exc.response.status_code} на {url}"
            ) from exc
        except httpx.HTTPError as exc:
            raise MikrotikError(f"Сбой связи с Mikrotik: {exc}") from exc

    async def get_active_stores(self) -> list[StoreInfo]:
        """Список активных магазинов из address-list (disabled отфильтрованы)."""
        entries = await self._get(
            "ip/firewall/address-list", params={"list": self._address_list}
        )
        stores: list[StoreInfo] = []
        for entry in entries:
            if _is_disabled(entry):
                continue
            meta = parse_comment(entry.get("comment"))
            mikrotik_id = meta.get("id")
            if not mikrotik_id:
                continue  # запись без идентификатора магазина пропускаем
            stores.append(
                StoreInfo(
                    mikrotik_id=mikrotik_id,
                    name=meta.get("name", mikrotik_id),
                    subnet=entry.get("address"),
                    sim_number=meta.get("sim"),
                    lte_interface=meta.get("lte"),
                    is_active=True,
                )
            )
        return stores
