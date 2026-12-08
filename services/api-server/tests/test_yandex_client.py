from unittest.mock import AsyncMock

import pytest

from app.clients.yandex_oauth import (
    YandexIDClient,
    YandexOAuthError,
    YandexTokenResponse,
    YandexUserInfo,
)


@pytest.mark.asyncio
async def test_exchange_code_success():
    client = YandexIDClient()
    client._post = AsyncMock(return_value={
        "access_token": "ya.a.ok",
        "refresh_token": "ya.r.ok",
        "token_type": "bearer",
        "expires_in": 3600,
        "scope": "login:info login:email",
    })

    tokens = await client.exchange_code(
        code="code",
        code_verifier="v" * 43,
        device_id="device-1",
    )

    assert isinstance(tokens, YandexTokenResponse)
    assert tokens.access_token == "ya.a.ok"
    assert tokens.refresh_token == "ya.r.ok"
    client._post.assert_awaited_once_with(
        "/internal/v1/oauth/exchange",
        {
            "provider": "yandex",
            "code": "code",
            "code_verifier": "v" * 43,
            "device_id": "device-1",
        },
    )


@pytest.mark.asyncio
async def test_exchange_code_yandex_error_raises():
    client = YandexIDClient()
    client._post = AsyncMock(side_effect=YandexOAuthError(400, "invalid_grant", "code expired"))

    with pytest.raises(YandexOAuthError) as exc:
        await client.exchange_code(code="bad", code_verifier="v" * 43, device_id="device-1")

    assert "invalid_grant" in str(exc.value)


@pytest.mark.asyncio
async def test_refresh_tokens_success():
    client = YandexIDClient()
    client._post = AsyncMock(return_value={
        "access_token": "ya.a.next",
        "refresh_token": "ya.r.next",
        "token_type": "bearer",
        "expires_in": 3600,
    })

    tokens = await client.refresh_tokens(refresh_token="ya.r.old")

    assert tokens.access_token == "ya.a.next"
    assert tokens.refresh_token == "ya.r.next"
    client._post.assert_awaited_once_with(
        "/internal/v1/oauth/refresh",
        {
            "provider": "yandex",
            "refresh_token": "ya.r.old",
        },
    )


@pytest.mark.asyncio
async def test_get_user_info_success():
    client = YandexIDClient()
    client._post = AsyncMock(return_value={
        "id": "1000034426",
        "first_name": "Ivan",
        "last_name": "Petrov",
        "default_email": "ivan@example.com",
        "default_phone": {"id": 1, "number": "+79991234567"},
        "is_avatar_empty": False,
        "default_avatar_id": "131652443",
    })

    info = await client.get_user_info(access_token="ya.a.ok")

    assert isinstance(info, YandexUserInfo)
    assert info.id == "1000034426"
    assert info.default_phone["number"] == "+79991234567"


@pytest.mark.asyncio
async def test_get_user_info_empty_profile_raises():
    client = YandexIDClient()
    client._post = AsyncMock(side_effect=YandexOAuthError(502, "no_user", "empty profile"))

    with pytest.raises(YandexOAuthError) as exc:
        await client.get_user_info(access_token="ya.a.ok")

    assert exc.value.error == "no_user"


@pytest.mark.asyncio
async def test_internal_gateway_401_maps_to_502_and_empty_desc_preserved():
    from unittest.mock import patch
    import httpx
    from app.services.oauth import OAuthService

    client = YandexIDClient()
    with patch(
        "app.clients.yandex_oauth.integrations.request",
        AsyncMock(return_value=httpx.Response(401, json={"detail": "unauthorized"})),
    ):
        with pytest.raises(YandexOAuthError) as exc:
            await client.refresh_tokens(refresh_token="rt")

    assert exc.value.status_code == 502
    assert OAuthService._is_provider_auth_error(exc.value) is False

    with patch(
        "app.clients.yandex_oauth.integrations.request",
        AsyncMock(
            return_value=httpx.Response(
                400,
                json={"status_code": 400, "error": "invalid_grant", "description": "", "provider_error": True},
            )
        ),
    ):
        with pytest.raises(YandexOAuthError) as exc2:
            await client.exchange_code(code="c", code_verifier="v", device_id="d")

    assert exc2.value.description == ""
