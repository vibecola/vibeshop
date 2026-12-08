import json
from datetime import UTC, datetime, timedelta
from unittest.mock import ANY, AsyncMock, MagicMock

import pytest

from app.clients import notifications
from app.clients.vk_oauth import VKIDClient, VKTokenResponse, VKUserInfo
from app.clients.yandex_oauth import YandexIDClient, YandexOAuthError, YandexTokenResponse, YandexUserInfo
from app.services.oauth import OAuthService
from app.utils.short_code import CODE_LENGTH, encode_id
from generated import notifications_pb2 as notifications_pb


def _vk_client():
    vk_client = MagicMock(spec=VKIDClient)
    vk_client.exchange_code = AsyncMock(return_value=VKTokenResponse(
        access_token="vk1.a", refresh_token="vk1.r", id_token="ey",
        expires_in=86400, user_id=99, state="s" * 32,
    ))
    vk_client.get_user_info = AsyncMock(return_value=VKUserInfo(
        user_id=99, first_name="Ivan", last_name="Petrov", email="i@e.com",
    ))
    vk_client.get_public_info = AsyncMock(return_value={
        "user_id": "99",
        "first_name": "Ivan",
        "last_name": "P.",
        "email": "iv***@vk.com",
        "avatar": "https://sun.vk.com/a.jpg",
        "phone": "+7999 *** ** 67",
    })
    vk_client.refresh_tokens = AsyncMock(return_value=VKTokenResponse(
        access_token="vk1.a.next", refresh_token="vk1.r.next", id_token="ey-next",
        expires_in=86400, user_id=99, state="",
    ))
    vk_client.revoke = AsyncMock()
    return vk_client


def _session(**overrides):
    """Строка customer.sessions после миграции 171: своя пара токенов провайдера."""
    return {
        "id": 10,
        "oauth_account_id": 7,
        "refresh_token_hash": "hash",
        "device_id": "dev-1",
        "platform": "ios",
        "ip_address": "1.2.3.4",
        "user_agent": "TestUA",
        "expires_at": datetime.now(UTC) + timedelta(days=30),
        "last_used_at": datetime.now(UTC),
        "is_revoked": False,
        "access_token": "vk1.a",
        "refresh_token": "vk1.r",
        "id_token": "ey",
        "token_expires_at": datetime.now(UTC) - timedelta(minutes=1),
        "tokens_on_account": False,
        **overrides,
    }


def _legacy_session(**overrides):
    """Сессия, заведённая до миграции 171: токены лежат в аккаунте."""
    return _session(
        access_token=None, refresh_token=None, id_token=None, token_expires_at=None,
        tokens_on_account=True, **overrides,
    )


def _account(**overrides):
    return {
        "id": 7,
        "provider": "vk",
        "provider_user_id": "99",
        "access_token": None,
        "refresh_token": None,
        "id_token": None,
        "token_expires_at": None,
        **overrides,
    }


@pytest.fixture
def setup():
    vk_client = _vk_client()

    oauth_repo = MagicMock()
    oauth_repo.get_by_provider = AsyncMock(return_value=None)
    oauth_repo.get_by_id = AsyncMock(return_value=_account())
    oauth_repo.upsert = AsyncMock(return_value={"id": 7, "provider": "vk", "provider_user_id": "99"})
    oauth_repo.update_tokens = AsyncMock()
    oauth_repo.clear_tokens = AsyncMock()

    oauth_session_repo = MagicMock()
    oauth_session_repo.create = AsyncMock(return_value=10)
    # consume_active атомарно помечает revoked и возвращает строку
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=_session(is_revoked=True))
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_session())
    oauth_session_repo.revoke = AsyncMock()
    oauth_session_repo.revoke_all_for_account = AsyncMock()
    oauth_session_repo.revoke_for_device = AsyncMock(return_value=[])
    oauth_session_repo.has_active_sessions = AsyncMock(return_value=False)
    oauth_session_repo.clear_tokens = AsyncMock()

    redis = AsyncMock()
    redis.set = AsyncMock()
    redis.get = AsyncMock(return_value=json.dumps({
        "oauth_account_id": 7, "provider": "vk", "provider_user_id": "99",
        "platform": "ios", "device_id": "dev-1", "refresh_token_hash": "hash",
    }))
    redis.delete = AsyncMock()

    return vk_client, oauth_repo, oauth_session_repo, redis


def _svc(oauth_repo, oauth_session_repo, redis, *, vk_ios, vk_android=None, yandex_client=None):
    return OAuthService(
        vk_client_ios=vk_ios,
        vk_client_android=vk_android or vk_ios,
        yandex_client=yandex_client,
        oauth_repo=oauth_repo,
        oauth_session_repo=oauth_session_repo,
        redis=redis,
    )


def _yandex_client(**methods):
    client = MagicMock(spec=YandexIDClient)
    for name, value in methods.items():
        setattr(client, name, value)
    return client


# --- вход ---

@pytest.mark.asyncio
async def test_login_vk_new_user_returns_our_token_pair(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.login_vk(
        code="c", code_verifier="v" * 43, device_id="dev-1",
        redirect_uri="https://x/cb", state="s" * 32, platform="ios",
        ip="1.2.3.4", user_agent="TestUA",
    )

    assert result["is_new"] is True
    assert result["access_token"]
    assert result["refresh_token"]
    assert result["user"]["provider_user_id"] == "99"
    oauth_repo.get_by_provider.assert_awaited_once_with("vk", "99")
    oauth_repo.upsert.assert_awaited_once_with(provider="vk", provider_user_id="99")
    redis.pipeline.assert_awaited_once()


@pytest.mark.asyncio
async def test_login_vk_puts_provider_tokens_on_the_session(setup):
    """Пара VK выдана приложением платформы — она едет в сессию, не в аккаунт."""
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.login_vk(
        code="c", code_verifier="v" * 43, device_id="dev-1",
        redirect_uri="https://x/cb", state="s" * 32, platform="ios",
        ip="1.2.3.4", user_agent="TestUA",
    )

    oauth_session_repo.create.assert_awaited_once_with(
        oauth_account_id=7,
        refresh_token_hash=ANY,
        device_id="dev-1",
        platform="ios",
        ip="1.2.3.4",
        user_agent="TestUA",
        expires_at=ANY,
        notification_login_generation=None,
        access_token="vk1.a",
        refresh_token="vk1.r",
        id_token="ey",
        token_expires_at=ANY,
    )
    oauth_repo.update_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_login_vk_from_second_platform_lands_in_same_account(setup):
    """NEC-415: айфон и андроид одного человека — один аккаунт, две сессии."""
    _, oauth_repo, oauth_session_repo, redis = setup
    vk_ios, vk_android = _vk_client(), _vk_client()
    oauth_repo.get_by_provider = AsyncMock(return_value={
        "id": 7, "provider": "vk", "provider_user_id": "99", "deleted_at": None, "anonymized_at": None,
    })
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_ios, vk_android=vk_android)

    result = await svc.login_vk(
        code="c", code_verifier="v" * 43, device_id="phone-2",
        redirect_uri="https://x/cb", state="s" * 32, platform="android",
        ip=None, user_agent=None,
    )

    assert result["is_new"] is False
    vk_android.exchange_code.assert_awaited_once()
    vk_ios.exchange_code.assert_not_awaited()
    oauth_repo.get_by_provider.assert_awaited_once_with("vk", "99")
    kwargs = oauth_session_repo.create.await_args.kwargs
    assert kwargs["oauth_account_id"] == 7
    assert kwargs["platform"] == "android"


@pytest.mark.asyncio
async def test_login_vk_revokes_existing_device_session(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_repo.get_by_provider = AsyncMock(return_value={"id": 7, "provider": "vk", "provider_user_id": "99"})
    oauth_session_repo.revoke_for_device = AsyncMock(return_value=["old-hash"])
    redis.smembers = AsyncMock(return_value=set())
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.login_vk(
        code="c", code_verifier="v" * 43, device_id="dev-1",
        redirect_uri="https://x/cb", state="s" * 32, platform="ios",
        ip="1.2.3.4", user_agent="TestUA",
    )

    oauth_session_repo.revoke_for_device.assert_awaited_once_with(7, "dev-1")


@pytest.mark.asyncio
async def test_login_vk_raises_on_vk_error(setup):
    from fastapi import HTTPException

    from app.clients.vk_oauth import VKOAuthError

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.exchange_code = AsyncMock(side_effect=VKOAuthError(400, "invalid_grant", "expired"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.login_vk(
            code="bad", code_verifier="v" * 43, device_id="d",
            redirect_uri="https://x/cb", state="s" * 32, platform="ios",
            ip=None, user_agent=None,
        )
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_login_vk_returns_502_on_temporary_vk_error(setup):
    from fastapi import HTTPException

    from app.clients.vk_oauth import VKOAuthError

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.exchange_code = AsyncMock(side_effect=VKOAuthError(503, "network_error", "timeout"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.login_vk(
            code="bad", code_verifier="v" * 43, device_id="d",
            redirect_uri="https://x/cb", state="s" * 32, platform="ios",
            ip=None, user_agent=None,
        )

    assert exc.value.status_code == 502
    assert exc.value.detail == "VK временно недоступен"


@pytest.mark.asyncio
async def test_login_vk_raises_on_state_mismatch(setup):
    from fastapi import HTTPException

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.exchange_code = AsyncMock(return_value=VKTokenResponse(
        access_token="vk1.a", refresh_token="vk1.r", id_token="ey",
        expires_in=86400, user_id=99, state="wrong-state",
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.login_vk(
            code="c", code_verifier="v" * 43, device_id="dev-1",
            redirect_uri="https://x/cb", state="s" * 32, platform="ios",
            ip="1.2.3.4", user_agent="TestUA",
        )

    assert exc.value.status_code == 401
    assert "OAuth-сессию" in exc.value.detail


@pytest.mark.asyncio
async def test_login_yandex_new_user_returns_our_token_pair(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    yandex_client = _yandex_client(
        exchange_code=AsyncMock(return_value=YandexTokenResponse(
            access_token="ya.a", refresh_token="ya.r", expires_in=3600,
        )),
        get_user_info=AsyncMock(return_value=YandexUserInfo(
            id="1000034426",
            first_name="Ivan",
            last_name="Petrov",
            default_email="ivan@yandex.ru",
            default_phone={"id": 1, "number": "+79991234567"},
            is_avatar_empty=False,
            default_avatar_id="131652443",
        )),
    )
    oauth_repo.upsert = AsyncMock(return_value={"id": 8, "provider": "yandex", "provider_user_id": "1000034426"})
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client, yandex_client=yandex_client)

    result = await svc.login_yandex(
        code="c",
        code_verifier="v" * 43,
        device_id="dev-1",
        redirect_uri="https://x/cb",
        state="s" * 32,
        platform="ios",
        ip="1.2.3.4",
        user_agent="TestUA",
    )

    assert result["is_new"] is True
    assert result["access_token"]
    assert result["refresh_token"]
    assert result["user"]["provider"] == "yandex"
    assert result["user"]["provider_user_id"] == "1000034426"
    assert result["user"]["avatar"] == "https://avatars.yandex.net/get-yapic/131652443/islands-200"
    yandex_client.exchange_code.assert_awaited_once_with(
        code="c",
        code_verifier="v" * 43,
        device_id="dev-1",
    )
    oauth_repo.get_by_provider.assert_awaited_once_with("yandex", "1000034426")
    oauth_repo.upsert.assert_awaited_once_with(provider="yandex", provider_user_id="1000034426")
    kwargs = oauth_session_repo.create.await_args.kwargs
    assert kwargs["oauth_account_id"] == 8
    assert kwargs["access_token"] == "ya.a"
    assert kwargs["refresh_token"] == "ya.r"
    assert kwargs["id_token"] is None


@pytest.mark.asyncio
async def test_login_yandex_revokes_existing_device_session(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    yandex_client = _yandex_client(
        exchange_code=AsyncMock(return_value=YandexTokenResponse(
            access_token="ya.a", refresh_token="ya.r", expires_in=3600,
        )),
        get_user_info=AsyncMock(return_value=YandexUserInfo(id="1000034426")),
    )
    account = {"id": 8, "provider": "yandex", "provider_user_id": "1000034426"}
    oauth_repo.get_by_provider = AsyncMock(return_value=account)
    oauth_repo.upsert = AsyncMock(return_value=account)
    oauth_session_repo.revoke_for_device = AsyncMock(return_value=["old-hash"])
    redis.smembers = AsyncMock(return_value=set())
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client, yandex_client=yandex_client)

    await svc.login_yandex(
        code="c",
        code_verifier="v" * 43,
        device_id="dev-1",
        redirect_uri="https://x/cb",
        state=None,
        platform="ios",
        ip=None,
        user_agent=None,
    )

    oauth_session_repo.revoke_for_device.assert_awaited_once_with(8, "dev-1")


# --- обновление пары ---

@pytest.mark.asyncio
async def test_refresh_mobile_tokens_rotates_pair_and_refreshes_vk(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.refresh_mobile_tokens(
        refresh_token="client-refresh",
        ip="1.2.3.4",
        user_agent="TestUA",
    )

    assert result["access_token"]
    assert result["refresh_token"]
    vk_client.refresh_tokens.assert_awaited_once_with(refresh_token="vk1.r", device_id="dev-1")
    oauth_session_repo.consume_active_by_token_hash.assert_awaited_once()
    oauth_session_repo.revoke.assert_not_awaited()
    kwargs = oauth_session_repo.create.await_args.kwargs
    assert kwargs["access_token"] == "vk1.a.next"
    assert kwargs["refresh_token"] == "vk1.r.next"
    assert kwargs["id_token"] == "ey-next"
    # своя пара сессии в аккаунт не пишется
    oauth_repo.update_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_uses_vk_client_of_session_platform(setup):
    _, oauth_repo, oauth_session_repo, redis = setup
    vk_ios, vk_android = _vk_client(), _vk_client()
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(
        return_value=_session(is_revoked=True, platform="android")
    )
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_ios, vk_android=vk_android)

    await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    vk_android.refresh_tokens.assert_awaited_once()
    vk_ios.refresh_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_carries_valid_tokens_to_new_session_without_calling_vk(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    valid_until = datetime.now(UTC) + timedelta(hours=1)
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(
        return_value=_session(is_revoked=True, token_expires_at=valid_until)
    )
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    vk_client.refresh_tokens.assert_not_awaited()
    kwargs = oauth_session_repo.create.await_args.kwargs
    assert kwargs["access_token"] == "vk1.a"
    assert kwargs["refresh_token"] == "vk1.r"
    assert kwargs["id_token"] == "ey"
    assert kwargs["token_expires_at"] == valid_until


@pytest.mark.asyncio
async def test_legacy_session_survives_refresh_and_moves_tokens_to_itself(setup):
    """Сессия до миграции 171 не должна отлететь: токены берутся из аккаунта,
    а новая пара получает их себе."""
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    valid_until = datetime.now(UTC) + timedelta(hours=1)
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=_legacy_session(is_revoked=True))
    oauth_repo.get_by_id = AsyncMock(return_value=_account(
        access_token="acc.a", refresh_token="acc.r", id_token="acc.ey", token_expires_at=valid_until,
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    assert result["access_token"]
    vk_client.refresh_tokens.assert_not_awaited()
    kwargs = oauth_session_repo.create.await_args.kwargs
    assert kwargs["access_token"] == "acc.a"
    assert kwargs["refresh_token"] == "acc.r"
    assert kwargs["id_token"] == "acc.ey"


@pytest.mark.asyncio
async def test_legacy_session_refreshing_vk_writes_pair_back_to_account(setup):
    """VK гасит прежний refresh-токен, а соседние старые сессии читают пару из
    аккаунта — обновлённая пара должна попасть и туда."""
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=_legacy_session(is_revoked=True))
    oauth_repo.get_by_id = AsyncMock(return_value=_account(
        access_token="acc.a", refresh_token="acc.r", id_token="acc.ey",
        token_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    vk_client.refresh_tokens.assert_awaited_once_with(refresh_token="acc.r", device_id="dev-1")
    oauth_repo.update_tokens.assert_awaited_once_with(
        7, access_token="vk1.a.next", refresh_token="vk1.r.next", id_token="ey-next", token_expires_at=ANY,
    )
    assert oauth_session_repo.create.await_args.kwargs["refresh_token"] == "vk1.r.next"


@pytest.mark.asyncio
@pytest.mark.parametrize("login_generation, expected_generation", [(None, 10), (4, 4)])
async def test_refresh_local_session_creates_pair_without_provider_tokens(
    setup, login_generation, expected_generation
):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_repo.get_by_id = AsyncMock(return_value=_account(provider="local", provider_user_id="u@e.com"))
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(
        return_value=_legacy_session(is_revoked=True, notification_login_generation=login_generation)
    )
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    kwargs = oauth_session_repo.create.await_args.kwargs
    assert "access_token" not in kwargs
    assert kwargs["notification_login_generation"] == expected_generation
    vk_client.refresh_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_detects_reuse_and_wipes_all_sessions(setup):
    from fastapi import HTTPException

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    # Атомарный consume возвращает None (сессия уже revoked → reuse)
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=None)
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_session(is_revoked=True))
    redis.smembers = AsyncMock(return_value={"old-token-1", "old-token-2"})
    redis.mget = AsyncMock(return_value=[None, None])
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.refresh_mobile_tokens(refresh_token="stolen", ip="1.2.3.4", user_agent="UA")

    assert exc.value.status_code == 401
    oauth_session_repo.revoke_all_for_account.assert_awaited_once_with(7)
    redis.smembers.assert_awaited_once()


@pytest.mark.asyncio
async def test_refresh_mobile_tokens_returns_502_on_temporary_vk_error(setup):
    from fastapi import HTTPException

    from app.clients.vk_oauth import VKOAuthError

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.refresh_tokens = AsyncMock(side_effect=VKOAuthError(503, "network_error", "timeout"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.refresh_mobile_tokens(
            refresh_token="client-refresh",
            ip="1.2.3.4",
            user_agent="TestUA",
        )

    assert exc.value.status_code == 502
    assert exc.value.detail == "VK временно недоступен"
    oauth_repo.clear_tokens.assert_not_awaited()
    oauth_session_repo.clear_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_mobile_tokens_refreshes_yandex_provider_tokens(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    yandex_client = _yandex_client(refresh_tokens=AsyncMock(return_value=YandexTokenResponse(
        access_token="ya.a.next",
        refresh_token="ya.r.next",
        expires_in=3600,
    )))
    oauth_repo.get_by_id = AsyncMock(return_value=_account(id=8, provider="yandex", provider_user_id="1000034426"))
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=_session(
        is_revoked=True, oauth_account_id=8, access_token="ya.a", refresh_token="ya.r", id_token=None,
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client, yandex_client=yandex_client)

    result = await svc.refresh_mobile_tokens(
        refresh_token="client-refresh",
        ip="1.2.3.4",
        user_agent="TestUA",
    )

    assert result["access_token"]
    assert result["refresh_token"]
    yandex_client.refresh_tokens.assert_awaited_once_with(refresh_token="ya.r")
    kwargs = oauth_session_repo.create.await_args.kwargs
    assert kwargs["oauth_account_id"] == 8
    assert kwargs["access_token"] == "ya.a.next"
    assert kwargs["refresh_token"] == "ya.r.next"
    assert kwargs["id_token"] is None


@pytest.mark.asyncio
async def test_refresh_clears_only_session_tokens_on_invalid_grant(setup):
    from fastapi import HTTPException

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    yandex_client = _yandex_client(
        refresh_tokens=AsyncMock(side_effect=YandexOAuthError(400, "invalid_grant", "expired")),
    )
    oauth_repo.get_by_id = AsyncMock(return_value=_account(id=8, provider="yandex", provider_user_id="1000034426"))
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=_session(
        is_revoked=True, oauth_account_id=8, access_token="ya.a", refresh_token="ya.r", id_token=None,
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client, yandex_client=yandex_client)

    with pytest.raises(HTTPException) as exc:
        await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    assert exc.value.status_code == 401
    oauth_session_repo.clear_tokens.assert_awaited_once_with(10)
    oauth_repo.clear_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_refresh_clears_account_tokens_on_invalid_grant(setup):
    from fastapi import HTTPException

    from app.clients.vk_oauth import VKOAuthError

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.refresh_tokens = AsyncMock(side_effect=VKOAuthError(400, "invalid_grant", "expired"))
    oauth_session_repo.consume_active_by_token_hash = AsyncMock(return_value=_legacy_session(is_revoked=True))
    oauth_repo.get_by_id = AsyncMock(return_value=_account(
        access_token="acc.a", refresh_token="acc.r", id_token="acc.ey",
        token_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.refresh_mobile_tokens(refresh_token="client-refresh", ip=None, user_agent=None)

    assert exc.value.status_code == 401
    oauth_repo.clear_tokens.assert_awaited_once_with(7)
    oauth_session_repo.clear_tokens.assert_not_awaited()


# --- текущий пользователь ---

@pytest.mark.asyncio
async def test_get_current_mobile_session_reads_only_redis(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.get_current_mobile_session("access-token")

    assert result["oauth_account_id"] == 7
    redis.get.assert_awaited_once_with("session:mobile:access-token")
    oauth_repo.get_by_id.assert_not_awaited()
    vk_client.get_public_info.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_current_mobile_user_uses_session_id_token(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_session(id_token="ey-own"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.get_current_mobile_user("access-token")

    assert result["provider"] == "vk"
    assert result["provider_user_id"] == "99"
    oauth_session_repo.get_by_token_hash.assert_awaited_once_with("hash")
    vk_client.get_public_info.assert_awaited_once_with(id_token="ey-own")


@pytest.mark.asyncio
async def test_get_current_mobile_user_legacy_session_uses_account_id_token(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_legacy_session())
    oauth_repo.get_by_id = AsyncMock(return_value=_account(id_token="acc.ey", refresh_token="acc.r"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.get_current_mobile_user("access-token")

    vk_client.get_public_info.assert_awaited_once_with(id_token="acc.ey")


@pytest.mark.asyncio
async def test_get_current_mobile_user_returns_401_on_invalid_vk_token(setup):
    from fastapi import HTTPException

    from app.clients.vk_oauth import VKOAuthError

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.get_public_info = AsyncMock(side_effect=VKOAuthError(401, "invalid_token", "expired"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.get_current_mobile_user("access-token")

    assert exc.value.status_code == 401
    assert "Войдите заново" in exc.value.detail


@pytest.mark.asyncio
async def test_get_current_mobile_user_returns_401_without_session_tokens(setup):
    from fastapi import HTTPException

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_session(id_token=None))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.get_current_mobile_user("access-token")

    assert exc.value.status_code == 401
    vk_client.get_public_info.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_current_mobile_user_returns_502_when_vk_is_unavailable(setup):
    from fastapi import HTTPException

    from app.clients.vk_oauth import VKOAuthError

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    vk_client.get_public_info = AsyncMock(side_effect=VKOAuthError(503, "network_error", "timeout"))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    with pytest.raises(HTTPException) as exc:
        await svc.get_current_mobile_user("access-token")

    assert exc.value.status_code == 502
    assert exc.value.detail == "VK временно недоступен"


@pytest.mark.asyncio
async def test_get_current_mobile_user_returns_yandex_profile(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    yandex_client = _yandex_client(get_user_info=AsyncMock(return_value=YandexUserInfo(
        id="1000034426",
        first_name="Ivan",
        last_name="Petrov",
        default_email="ivan@yandex.ru",
        is_avatar_empty=True,
        default_avatar_id="empty",
    )))
    oauth_repo.get_by_id = AsyncMock(return_value=_account(id=8, provider="yandex", provider_user_id="1000034426"))
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_session(
        oauth_account_id=8, access_token="ya.a", refresh_token="ya.r", id_token=None,
    ))
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client, yandex_client=yandex_client)

    result = await svc.get_current_mobile_user("access-token")

    assert result["provider"] == "yandex"
    assert result["provider_user_id"] == "1000034426"
    assert result["email"] == "ivan@yandex.ru"
    assert result["avatar"] == ""
    yandex_client.get_user_info.assert_awaited_once_with(access_token="ya.a")


@pytest.mark.asyncio
async def test_get_current_mobile_user_local_skips_provider(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 42, "provider": "local", "provider_user_id": "ivan@example.com",
        "access_token": None, "refresh_token": None,
        "id_token": None, "token_expires_at": None,
        "email": "ivan@example.com",
        "full_name": "Иван Петров", "phone": "+79990001122",
    })
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.get_current_mobile_user("access-token")

    assert result["provider"] == "local"
    assert result["login"] == ""  # логина больше нет — всегда пустой
    assert result["email"] == "ivan@example.com"
    assert result["oauth_account_id"] == 42
    assert result["qr_code"] == encode_id(42)
    vk_client.get_public_info.assert_not_awaited()
    oauth_session_repo.get_by_token_hash.assert_not_awaited()


# --- выход ---

@pytest.mark.asyncio
async def test_logout_delivers_notification_revocation_with_committed_cutoff(setup, monkeypatch):
    from fastapi import HTTPException

    vk_client, oauth_repo, oauth_session_repo, redis = setup
    revoked_at = datetime(2026, 12, 2, tzinfo=UTC)
    oauth_session_repo.revoke_with_notification_cleanup = AsyncMock(return_value=revoked_at)
    rpc = AsyncMock(side_effect=HTTPException(503))
    monkeypatch.setattr(notifications, "enabled", lambda: True)
    monkeypatch.setattr(notifications, "call", rpc)
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.logout(access_token="access-token")

    oauth_session_repo.revoke_with_notification_cleanup.assert_awaited_once_with("hash", 7, "dev-1")
    rpc.assert_awaited_once_with(
        "RemoveDevice",
        notifications_pb.RemoveDeviceRequest(
            account_id=7, installation_id="dev-1", revoked_at=revoked_at.isoformat()
        ),
        timeout=1,
    )
    redis.delete.assert_awaited()


@pytest.mark.asyncio
async def test_logout_preserves_legacy_device_ids_outside_notifications(setup, monkeypatch):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    session = json.loads(await redis.get("access-token"))
    session["device_id"] = "legacy device with spaces"
    redis.get.return_value = json.dumps(session)
    oauth_session_repo.revoke_with_notification_cleanup = AsyncMock()
    monkeypatch.setattr(notifications, "enabled", lambda: True)
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.logout(access_token="access-token")

    oauth_session_repo.revoke_with_notification_cleanup.assert_not_awaited()
    oauth_session_repo.revoke.assert_awaited_once_with(10)


@pytest.mark.asyncio
async def test_logout_revokes_own_session_pair_with_its_platform_client(setup):
    """Своя пара отзывается всегда: другие устройства входили отдельно."""
    _, oauth_repo, oauth_session_repo, redis = setup
    vk_ios, vk_android = _vk_client(), _vk_client()
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_session(platform="android", access_token="own.a"))
    oauth_session_repo.has_active_sessions = AsyncMock(return_value=True)
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_ios, vk_android=vk_android)

    await svc.logout(access_token="access-token")

    oauth_session_repo.revoke.assert_awaited_once_with(10)
    vk_android.revoke.assert_awaited_once_with(access_token="own.a")
    vk_ios.revoke.assert_not_awaited()
    oauth_session_repo.clear_tokens.assert_awaited_once_with(10)
    oauth_repo.clear_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_logout_legacy_keeps_account_tokens_when_other_sessions_exist(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_legacy_session())
    oauth_repo.get_by_id = AsyncMock(return_value=_account(access_token="acc.a", refresh_token="acc.r"))
    oauth_session_repo.has_active_sessions = AsyncMock(return_value=True)
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.logout(access_token="access-token")

    oauth_session_repo.revoke.assert_awaited_once_with(10)
    oauth_session_repo.has_active_sessions.assert_awaited_once_with(7, exclude_session_id=10)
    vk_client.revoke.assert_not_awaited()
    oauth_repo.clear_tokens.assert_not_awaited()


@pytest.mark.asyncio
async def test_logout_legacy_clears_account_tokens_when_last_session(setup):
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_session_repo.get_by_token_hash = AsyncMock(return_value=_legacy_session())
    oauth_repo.get_by_id = AsyncMock(return_value=_account(access_token="acc.a", refresh_token="acc.r"))
    oauth_session_repo.has_active_sessions = AsyncMock(return_value=False)
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    await svc.logout(access_token="access-token")

    vk_client.revoke.assert_awaited_once_with(access_token="acc.a")
    oauth_repo.clear_tokens.assert_awaited_once_with(7)


# --- профиль ---

@pytest.mark.asyncio
async def test_update_customer_profile_with_address(setup):
    """update_customer_profile передаёт адрес и координаты в репозиторий."""
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    oauth_repo.update_profile = AsyncMock(return_value={
        "id": 7, "full_name": None, "phone": None,
        "delivery_address": "ул. Ленина, 1",
        "delivery_latitude": 55.75, "delivery_longitude": 37.62,
    })
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)

    result = await svc.update_customer_profile(
        7,
        full_name=None,
        phone=None,
        delivery_address="ул. Ленина, 1",
        delivery_latitude=55.75,
        delivery_longitude=37.62,
    )

    assert result["delivery_address"] == "ул. Ленина, 1"
    oauth_repo.update_profile.assert_awaited_once()
    _, kwargs = oauth_repo.update_profile.call_args
    assert kwargs["delivery_latitude"] == 55.75


@pytest.mark.asyncio
async def test_update_customer_profile_raises_if_all_none(setup):
    """Если все поля None — должен упасть с HTTP 422."""
    vk_client, oauth_repo, oauth_session_repo, redis = setup
    svc = _svc(oauth_repo, oauth_session_repo, redis, vk_ios=vk_client)
    with pytest.raises(Exception) as exc_info:
        await svc.update_customer_profile(
            7,
            full_name=None, phone=None,
            delivery_address=None, delivery_latitude=None, delivery_longitude=None,
        )
    assert exc_info.value.status_code == 422


def test_qr_code_has_fixed_length_for_any_account_id():
    """Главное свойство QR-кода аккаунта: длина не зависит от величины id.

    Иначе QR у пользователя с id=7 и у пользователя с id=1234567 был бы
    разного размера — ради этого код и кодируется целиком, а не по значащим
    разрядам.
    """
    ids = [0, 1, 9, 10, 99, 12345, 1_000_000, 2_147_483_647, 8_031_810_175]
    codes = {OAuthService._qr_code(i) for i in ids}

    assert all(len(c) == CODE_LENGTH for c in codes)
    assert len(codes) == len(ids)  # биекция: разные id -> разные коды


def test_qr_code_empty_for_uncodable_id():
    """id вне диапазона (>= 26**7) -> пустая строка, а не падение."""
    assert OAuthService._qr_code(8_031_810_176) == ""
