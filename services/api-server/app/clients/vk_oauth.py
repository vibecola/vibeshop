from __future__ import annotations

import httpx
from pydantic import BaseModel

from app.clients import integrations
from app.utils.logging import get_logger

logger = get_logger("clients.vk_oauth")

_TIMEOUT = httpx.Timeout(12.0, connect=5.0)


class VKOAuthError(Exception):
    def __init__(self, status_code: int, error: str, description: str = ""):
        self.status_code = status_code
        self.error = error
        self.description = description
        super().__init__(f"VK OAuth [{status_code}]: {error} - {description}")


class VKTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    id_token: str = ""
    token_type: str = "bearer"
    expires_in: int
    user_id: int
    state: str = ""


class VKUserInfo(BaseModel):
    user_id: int
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    avatar: str = ""
    email: str = ""
    sex: int | None = None
    verified: bool | None = None
    birthday: str | None = None


class VKIDClient:
    def __init__(self, app_id: int = 0, *, platform: str = "ios"):
        self.app_id = app_id
        self.platform = platform

    async def aclose(self) -> None:
        return None

    async def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        device_id: str,
        redirect_uri: str,
        state: str,
    ) -> VKTokenResponse:
        payload = await self._post(
            "/internal/v1/oauth/exchange",
            {
                "provider": "vk",
                "platform": self.platform,
                "code": code,
                "code_verifier": code_verifier,
                "device_id": device_id,
                "redirect_uri": redirect_uri,
                "state": state,
            },
        )
        return VKTokenResponse(**payload)

    async def get_user_info(self, *, access_token: str) -> VKUserInfo:
        payload = await self._post(
            "/internal/v1/oauth/user-info",
            {
                "provider": "vk",
                "platform": self.platform,
                "access_token": access_token,
            },
        )
        return VKUserInfo(**payload)

    async def get_public_info(self, *, id_token: str) -> dict:
        return await self._post(
            "/internal/v1/oauth/public-info",
            {
                "provider": "vk",
                "platform": self.platform,
                "id_token": id_token,
            },
        )

    async def revoke(self, *, access_token: str) -> None:
        try:
            await self._post(
                "/internal/v1/oauth/revoke",
                {
                    "provider": "vk",
                    "platform": self.platform,
                    "access_token": access_token,
                },
            )
        except VKOAuthError as e:
            logger.warning(f"VK revoke failed (ignored): {e}")

    async def refresh_tokens(
        self,
        *,
        refresh_token: str,
        device_id: str,
        state: str = "",
    ) -> VKTokenResponse:
        data = {
            "provider": "vk",
            "platform": self.platform,
            "refresh_token": refresh_token,
            "device_id": device_id,
        }
        if state:
            data["state"] = state
        payload = await self._post("/internal/v1/oauth/refresh", data)
        return VKTokenResponse(**payload)

    async def _post(self, path: str, data: dict) -> dict:
        try:
            resp = await integrations.request("POST", path, json=data, timeout=_TIMEOUT)
        except httpx.HTTPError as e:
            raise VKOAuthError(503, "network_error", str(e)) from e

        try:
            body = resp.json()
        except Exception:
            body = {}

        if resp.status_code >= 400:
            if isinstance(body, dict) and body.get("provider_error"):
                desc = body["description"] if "description" in body else ""
                raise VKOAuthError(
                    int(body.get("status_code") or resp.status_code),
                    str(body.get("error") or "unknown"),
                    str(desc),
                )
            # Internal gateway error (e.g. X-Admin-Token mismatch, unconfigured app_id, bad payload):
            # MUST NOT expose 400/401, otherwise OAuthService treats it as a revoked provider token
            # and wipes the user's refresh session in Postgres.
            gw_status = 503 if resp.status_code == 503 else 502
            detail = (body.get("description") or body.get("detail") or "gateway error") if isinstance(body, dict) else "gateway error"
            raise VKOAuthError(gw_status, "gateway_error", str(detail))
        return body
