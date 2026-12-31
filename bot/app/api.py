from __future__ import annotations

from collections import OrderedDict
from typing import Any

import httpx

from app.config import settings


class BackendError(Exception):
    def __init__(self, detail: str, status: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.status = status


class Backend:
    """Thin async client for the HooshCard core API, authenticated per Telegram user."""

    def __init__(self) -> None:
        self._client = httpx.AsyncClient(base_url=settings.api_url, timeout=20)
        self._tokens: OrderedDict[int, str] = OrderedDict()

    def _store_token(self, telegram_id: int, token: str) -> None:
        self._tokens[telegram_id] = token
        self._tokens.move_to_end(telegram_id)
        while len(self._tokens) > 5000:
            self._tokens.popitem(last=False)

    async def close(self) -> None:
        await self._client.aclose()

    async def _token(self, telegram_id: int, username: str | None = None, first_name: str | None = None, referral_code: str | None = None) -> str:
        if telegram_id in self._tokens:
            return self._tokens[telegram_id]
        try:
            response = await self._client.post(
                "/api/auth/telegram-bot",
                json={
                    "telegram_id": telegram_id,
                    "username": username,
                    "first_name": first_name,
                    "referral_code": referral_code,
                },
                headers={"X-Bot-Secret": settings.bot_internal_secret},
            )
        except httpx.HTTPError as exc:
            raise BackendError("ارتباط با سرور موقتاً برقرار نشد", 503) from exc
        if response.status_code != 200:
            raise BackendError("احراز هویت ربات ناموفق بود", response.status_code)
        token = response.json()["access_token"]
        self._store_token(telegram_id, token)
        return token

    async def request(
        self,
        method: str,
        path: str,
        *,
        telegram_id: int,
        username: str | None = None,
        first_name: str | None = None,
        referral_code: str | None = None,
        json: dict[str, Any] | None = None,
    ) -> Any:
        token = await self._token(telegram_id, username, first_name, referral_code)
        try:
            response = await self._client.request(method, f"/api{path}", json=json, headers={"Authorization": f"Bearer {token}"})
            if response.status_code == 401:
                self._tokens.pop(telegram_id, None)
                token = await self._token(telegram_id, username, first_name, referral_code)
                response = await self._client.request(method, f"/api{path}", json=json, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise BackendError("ارتباط با سرور موقتاً برقرار نشد", 503) from exc
        if response.status_code >= 400:
            detail = "خطایی رخ داد"
            try:
                data = response.json()
                if isinstance(data.get("detail"), str):
                    detail = data["detail"]
            except Exception:  # noqa: BLE001
                pass
            raise BackendError(detail, response.status_code)
        return response.json()


backend = Backend()
