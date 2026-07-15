"""REST-клиент RouterOS: общая транспортная часть.

RouterOS 7.9+ отдаёт REST через сервис `www` (`http://<роутер>/rest/...`), basic-auth.
Ходим ВСЕГДА под одним общим сервисным кредом; пароль конкретного магазина хранится
в БД для людей и в интеграции не используется.
"""
from __future__ import annotations

import httpx


class MikrotikError(RuntimeError):
    """Ошибка обращения к Mikrotik REST API."""


class MikrotikRestClient:
    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        *,
        scheme: str = "http",
        verify_ssl: bool = False,
        timeout: float = 15.0,
    ) -> None:
        self._base_url = f"{scheme}://{host.rstrip('/')}"
        self._auth = (user, password)
        self._verify_ssl = verify_ssl
        self._timeout = timeout

    def _url(self, path: str) -> str:
        return f"{self._base_url}/rest/{path.lstrip('/')}"

    async def _request(self, method: str, path: str, **kwargs) -> list | dict | None:
        url = self._url(path)
        try:
            async with httpx.AsyncClient(
                auth=self._auth, verify=self._verify_ssl, timeout=self._timeout
            ) as client:
                resp = await client.request(method, url, **kwargs)
                resp.raise_for_status()
                if resp.status_code == 204 or not resp.content:
                    return None
                return resp.json()
        except httpx.HTTPStatusError as exc:
            raise MikrotikError(
                f"Mikrotik вернул {exc.response.status_code} на {url}"
            ) from exc
        except httpx.HTTPError as exc:
            raise MikrotikError(f"Сбой связи с Mikrotik {self._base_url}: {exc}") from exc

    async def get(self, path: str, params: dict | None = None) -> list | dict | None:
        return await self._request("GET", path, params=params)

    async def post(self, path: str, payload: dict | None = None) -> list | dict | None:
        return await self._request("POST", path, json=payload or {})

    async def delete(self, path: str) -> None:
        await self._request("DELETE", path)
