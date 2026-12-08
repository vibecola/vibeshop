from unittest.mock import AsyncMock

import pytest

from app.clients.vk_oauth import VKIDClient, VKOAuthError, VKTokenResponse, VKUserInfo


@pytest.mark.asyncio
async def test_exchange_code_success():
    client = VKIDClient(platform="ios")
    client._post = AsyncMock(return_value={
        "access_token": "vk1.a.ok",
        "refresh_token": "vk1.r.ok",
        "id_token": "eyJ.fake",
        "token_type": "bearer",
        "expires_in": 86400,
        "user_id": 99,
        "state": "s" * 32,
    })

    tokens = await client.exchange_code(
        code="c", code_verifier="v" * 43, device_id="d",
        redirect_uri="https://x.app/cb", state="s" * 32,
    )

    assert isinstance(tokens, VKTokenResponse)
    assert tokens.user_id == 99
    assert tokens.access_token == "vk1.a.ok"


@pytest.mark.asyncio
async def test_exchange_code_vk_error_raises():
    client = VKIDClient(platform="ios")
    client._post = AsyncMock(side_effect=VKOAuthError(400, "invalid_grant", "code expired"))

    with pytest.raises(VKOAuthError) as exc:
        await client.exchange_code(
            code="c", code_verifier="v" * 43, device_id="d",
            redirect_uri="https://x.app/cb", state="s" * 32,
        )
    assert "invalid_grant" in str(exc.value)


@pytest.mark.asyncio
async def test_get_user_info_success():
    client = VKIDClient(platform="ios")
    client._post = AsyncMock(return_value={
        "user_id": 99,
        "first_name": "Ivan",
        "last_name": "Petrov",
        "email": "ivan@example.com",
        "avatar": "https://cdn.example.com/a.jpg",
        "phone": "+79991234567",
        "verified": True,
        "sex": 2,
        "birthday": "01.01.1990",
    })

    info = await client.get_user_info(access_token="vk1.a.ok")

    assert isinstance(info, VKUserInfo)
    assert info.first_name == "Ivan"
    assert info.user_id == 99


@pytest.mark.asyncio
async def test_get_public_info_success():
    client = VKIDClient(platform="ios")
    client._post = AsyncMock(return_value={
        "user_id": "99",
        "first_name": "Ivan",
        "last_name": "P.",
        "email": "iv***@example.com",
        "avatar": "https://cdn.example.com/a.jpg",
        "phone": "+7999 *** ** 67",
    })

    info = await client.get_public_info(id_token="id-token")

    assert info["user_id"] == "99"
    assert info["first_name"] == "Ivan"


@pytest.mark.asyncio
async def test_refresh_tokens_success():
    client = VKIDClient(platform="android")
    client._post = AsyncMock(return_value={
        "access_token": "vk1.a.new",
        "refresh_token": "vk1.r.new",
        "id_token": "eyJ.next",
        "token_type": "bearer",
        "expires_in": 86400,
        "user_id": 99,
        "state": "",
    })

    tokens = await client.refresh_tokens(refresh_token="vk1.r.old", device_id="d")

    assert tokens.access_token == "vk1.a.new"
    assert tokens.refresh_token == "vk1.r.new"


@pytest.mark.asyncio
async def test_revoke_silently_ignores_error():
    client = VKIDClient(platform="ios")
    client._post = AsyncMock(side_effect=VKOAuthError(400, "bad", ""))

    await client.revoke(access_token="vk1.a.old")


@pytest.mark.asyncio
async def test_internal_gateway_401_does_not_look_like_provider_auth_error():
    """Внутренний 401 от integrations (X-Admin-Token) обязан стать 502 gateway_error,
    чтобы OAuthService не принял его за отказ VK и не стёр refresh_token пользователя."""
    from unittest.mock import patch
    import httpx
    from app.services.oauth import OAuthService

    client = VKIDClient(platform="ios")
    resp = httpx.Response(401, json={"detail": "unauthorized"})
    with patch("app.clients.vk_oauth.integrations.request", AsyncMock(return_value=resp)):
        with pytest.raises(VKOAuthError) as exc:
            await client.refresh_tokens(refresh_token="rt", device_id="d")

    assert exc.value.status_code == 502
    assert exc.value.error == "gateway_error"
    assert OAuthService._is_provider_auth_error(exc.value) is False


@pytest.mark.asyncio
async def test_provider_error_with_empty_description_does_not_leak_raw_json():
    from unittest.mock import patch
    import httpx

    client = VKIDClient(platform="ios")
    resp = httpx.Response(
        400,
        json={"status_code": 400, "error": "invalid_grant", "description": "", "provider_error": True},
    )
    with patch("app.clients.vk_oauth.integrations.request", AsyncMock(return_value=resp)):
        with pytest.raises(VKOAuthError) as exc:
            await client.exchange_code(
                code="c", code_verifier="v", device_id="d", redirect_uri="r", state="s"
            )

    assert exc.value.status_code == 400
    assert exc.value.error == "invalid_grant"
    assert exc.value.description == ""
