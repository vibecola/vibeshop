from __future__ import annotations

import httpx
from pydantic import BaseModel, Field

from app.clients import integrations
from app.utils.logging import get_logger

logger = get_logger("clients.yandex_oauth")

_TIMEOUT = httpx.Timeout(12.0, connect=5.0)


class YandexOAuthError(Exception):
    def __init__(self, status_code: int, error: str, description: str = ""):
        self.status_code = status_code
        self.error = error
        self.description = description
        super().__init__(f"Yandex OAuth [{status_code}]: {error} - {description}")


class YandexTokenResponse(BaseModel):
    access_token: str
    refresh_token: str = ""
    token_type: str = "bearer"
    expires_in: int
    scope: str = ""


class YandexUserInfo(BaseModel):
    id: str
    first_name: str = ""
    last_name: str = ""
    display_name: str = ""
    real_name: str = ""
    login: str = ""
    default_email: str = ""
    emails: list[str] = Field(default_factory=list)
    default_phone: dict | None = None
    is_avatar_empty: bool | None = None
    default_avatar_id: str = ""


class YandexIDClient:
    def __init__(self, client_id: str = "", client_secret: str | None = None):
        self.client_id = str(client_id)
        self.client_secret = client_secret or None

    async def aclose(self) -> None:
        return None

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        device_id: str,
    ) -> YandexTokenResponse:
        payload = await self._post(
            "/internal/v1/oauth/exchange",
            {
                "provider": "yandex",
                "code": code,
                "code_verifier": code_verifier,
                "device_id": device_id,
            },
        )
        return YandexTokenResponse(**payload)

    async def refresh_tokens(self, *, refresh_token: str) -> YandexTokenResponse:
        payload = await self._post(
            "/internal/v1/oauth/refresh",
            {
                "provider": "yandex",
                "refresh_token": refresh_token,
            },
        )
        return YandexTokenResponse(**payload)

    async def get_user_info(self, *, access_token: str) -> YandexUserInfo:
        payload = await self._post(
            "/internal/v1/oauth/user-info",
            {
                "provider": "yandex",
                "access_token": access_token,
            },
        )
        return YandexUserInfo(**payload)

    async def _post(self, path: str, data: dict) -> dict:
        try:
            resp = await integrations.request("POST", path, json=data, timeout=_TIMEOUT)
        except httpx.HTTPError as e:
            raise YandexOAuthError(503, "network_error", str(e)) from e

        try:
            body = resp.json()
        except Exception:
            body = {}

        if resp.status_code >= 400:
            if isinstance(body, dict) and body.get("provider_error"):
                desc = body["description"] if "description" in body else ""
                raise YandexOAuthError(
                    int(body.get("status_code") or resp.status_code),
                    str(body.get("error") or "unknown"),
                    str(desc),
                )
            gw_status = 503 if resp.status_code == 503 else 502
            detail = (body.get("description") or body.get("detail") or "gateway error") if isinstance(body, dict) else "gateway error"
            raise YandexOAuthError(gw_status, "gateway_error", str(detail))
        return body
