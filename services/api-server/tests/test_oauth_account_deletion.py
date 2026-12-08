"""Тесты удаления аккаунта мобильного пользователя (customer.oauth_accounts).

Покрывают:
- soft delete через сервис (отзыв сессий, чистка токенов провайдера, идемпотентность);
- воскрешение аккаунта повторным входом в рамках грейс-периода;
- SQL репозитория (soft_delete / restore / anonymize_expired);
- миграцию 119.
"""
import inspect
import json
import re
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.clients import notifications
from app.clients.vk_oauth import VKIDClient, VKOAuthError
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.services.oauth import OAuthService
from generated import notifications_pb2 as notifications_pb


def _make_service(oauth_repo, oauth_session_repo, redis, vk_client=None):
    vk_client = vk_client or MagicMock(spec=VKIDClient)
    return OAuthService(
        vk_client_ios=vk_client,
        vk_client_android=vk_client,
        oauth_repo=oauth_repo,
        oauth_session_repo=oauth_session_repo,
        redis=redis,
    )


@pytest.fixture
def sessions_repo():
    repo = MagicMock()
    repo.revoke_all_for_account = AsyncMock()
    repo.revoke_for_device = AsyncMock(return_value=[])
    repo.create = AsyncMock(return_value=10)
    repo.list_active_provider_tokens = AsyncMock(return_value=[
        {"id": 10, "platform": "ios", "access_token": "vk1.a", "tokens_on_account": False},
    ])
    repo.clear_tokens_for_account = AsyncMock()
    return repo


@pytest.fixture
def redis_mock():
    redis = AsyncMock()
    # _delete_access_sessions_for_account читает индекс access-токенов.
    redis.smembers = AsyncMock(return_value={"acc-token-1"})
    redis.delete = AsyncMock()
    # Счётчик попыток ввода кода — атомарный INCR отдельного ключа.
    redis.incr = AsyncMock(return_value=1)
    redis.expire = AsyncMock()
    return redis


@pytest.mark.asyncio
async def test_delete_tries_to_revoke_notifications_with_soft_delete_time(
    sessions_repo, redis_mock, monkeypatch
):
    deleted_at = datetime(2026, 12, 2, tzinfo=UTC)
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={"id": 7, "provider": "local"})
    oauth_repo.soft_delete = AsyncMock(return_value=deleted_at)
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "enabled", lambda: True)
    monkeypatch.setattr(notifications, "call", rpc)
    svc = _make_service(oauth_repo, sessions_repo, redis_mock)

    assert await svc.delete_mobile_account(7) == deleted_at

    rpc.assert_awaited_once_with(
        "RemoveAccount",
        notifications_pb.Account(account_id=7, revoked_at=deleted_at.isoformat()),
        timeout=1,
    )


@pytest.mark.asyncio
async def test_delete_vk_account_revokes_sessions_and_tokens(sessions_repo, redis_mock):
    deleted_at = datetime.now(UTC)
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 7, "provider": "vk", "provider_user_id": "99",
        "access_token": None, "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.soft_delete = AsyncMock(return_value=deleted_at)
    oauth_repo.clear_tokens = AsyncMock()

    vk_client = MagicMock(spec=VKIDClient)
    vk_client.revoke = AsyncMock()

    svc = _make_service(oauth_repo, sessions_repo, redis_mock, vk_client)
    result = await svc.delete_mobile_account(7)

    assert result == deleted_at
    oauth_repo.soft_delete.assert_awaited_once_with(7)
    sessions_repo.revoke_all_for_account.assert_awaited_once_with(7)
    redis_mock.delete.assert_awaited()  # access-сессии в Redis удалены
    vk_client.revoke.assert_awaited_once_with(access_token="vk1.a")
    oauth_repo.clear_tokens.assert_awaited_once_with(7)
    sessions_repo.clear_tokens_for_account.assert_awaited_once_with(7)


@pytest.mark.asyncio
async def test_delete_reads_tokens_before_revoking_sessions(sessions_repo, redis_mock):
    """После revoke_all живых сессий не остаётся — отзывать было бы нечего."""
    order = []
    sessions_repo.list_active_provider_tokens = AsyncMock(side_effect=lambda _: order.append("list") or [])
    sessions_repo.revoke_all_for_account = AsyncMock(side_effect=lambda _: order.append("revoke"))
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 7, "provider": "vk", "provider_user_id": "99",
        "access_token": None, "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.soft_delete = AsyncMock(return_value=datetime.now(UTC))
    oauth_repo.clear_tokens = AsyncMock()

    svc = _make_service(oauth_repo, sessions_repo, redis_mock)
    await svc.delete_mobile_account(7)

    assert order == ["list", "revoke"]


@pytest.mark.asyncio
async def test_delete_revokes_each_pair_with_its_platform_client(sessions_repo, redis_mock):
    """Своя пара — клиентом платформы сессии; общая пара старых сессий
    (tokens_on_account) — один раз, сколько бы сессий её ни читало."""
    sessions_repo.list_active_provider_tokens = AsyncMock(return_value=[
        {"id": 10, "platform": "ios", "access_token": "own.ios", "tokens_on_account": False},
        {"id": 11, "platform": "android", "access_token": None, "tokens_on_account": True},
        {"id": 12, "platform": "android", "access_token": None, "tokens_on_account": True},
    ])
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 7, "provider": "vk", "provider_user_id": "99",
        "access_token": "acc.a", "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.soft_delete = AsyncMock(return_value=datetime.now(UTC))
    oauth_repo.clear_tokens = AsyncMock()
    vk_ios = MagicMock(spec=VKIDClient)
    vk_ios.revoke = AsyncMock()
    vk_android = MagicMock(spec=VKIDClient)
    vk_android.revoke = AsyncMock()

    svc = OAuthService(
        vk_client_ios=vk_ios,
        vk_client_android=vk_android,
        oauth_repo=oauth_repo,
        oauth_session_repo=sessions_repo,
        redis=redis_mock,
    )
    await svc.delete_mobile_account(7)

    vk_ios.revoke.assert_awaited_once_with(access_token="own.ios")
    vk_android.revoke.assert_awaited_once_with(access_token="acc.a")


@pytest.mark.asyncio
async def test_delete_local_account_skips_provider_revoke(sessions_repo, redis_mock):
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 42, "provider": "local", "provider_user_id": "ivan",
        "access_token": None, "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.soft_delete = AsyncMock(return_value=datetime.now(UTC))
    oauth_repo.clear_tokens = AsyncMock()

    svc = _make_service(oauth_repo, sessions_repo, redis_mock)
    await svc.delete_mobile_account(42)

    sessions_repo.revoke_all_for_account.assert_awaited_once_with(42)
    sessions_repo.list_active_provider_tokens.assert_not_awaited()
    oauth_repo.clear_tokens.assert_not_awaited()  # у local нет токенов провайдера
    sessions_repo.clear_tokens_for_account.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_unknown_account_returns_404(sessions_repo, redis_mock):
    from fastapi import HTTPException

    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value=None)
    oauth_repo.soft_delete = AsyncMock()

    svc = _make_service(oauth_repo, sessions_repo, redis_mock)
    with pytest.raises(HTTPException) as exc:
        await svc.delete_mobile_account(999)

    assert exc.value.status_code == 404
    oauth_repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_is_idempotent_for_already_deleted(sessions_repo, redis_mock):
    existing_deleted_at = datetime.now(UTC)
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 7, "provider": "local", "provider_user_id": "ivan", "platform": "local",
        "access_token": None, "deleted_at": existing_deleted_at, "anonymized_at": None,
    })
    # soft_delete не тронул уже удалённую строку → None.
    oauth_repo.soft_delete = AsyncMock(return_value=None)
    oauth_repo.clear_tokens = AsyncMock()

    svc = _make_service(oauth_repo, sessions_repo, redis_mock)
    result = await svc.delete_mobile_account(7)

    assert result == existing_deleted_at  # вернули существующую метку


@pytest.mark.asyncio
async def test_vk_revoke_failure_does_not_break_delete(sessions_repo, redis_mock):
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={
        "id": 7, "provider": "vk", "provider_user_id": "99",
        "access_token": None, "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.soft_delete = AsyncMock(return_value=datetime.now(UTC))
    oauth_repo.clear_tokens = AsyncMock()

    vk_client = MagicMock(spec=VKIDClient)
    vk_client.revoke = AsyncMock(side_effect=VKOAuthError(401, "invalid_token", "expired"))

    svc = _make_service(oauth_repo, sessions_repo, redis_mock, vk_client)
    # Не должно упасть — revoke best-effort.
    await svc.delete_mobile_account(7)
    oauth_repo.clear_tokens.assert_awaited_once()


@pytest.mark.asyncio
async def test_verify_email_code_resurrects_soft_deleted_account(sessions_repo, redis_mock):
    from app.utils import security

    req = {"email": "u@e.com", "code_hash": security.hash_token("123456"),
           "attempts": 0, "device_id": None, "platform": None}
    redis_mock.get = AsyncMock(return_value=json.dumps(req))
    redis_mock.delete = AsyncMock()
    redis_mock.pipeline = AsyncMock()
    redis_mock.smembers = AsyncMock(return_value=set())

    oauth_repo = MagicMock()
    oauth_repo.get_local_by_email = AsyncMock(return_value={
        "id": 42, "provider": "local", "provider_user_id": "u@e.com", "platform": "local",
        "email": "u@e.com", "full_name": None, "phone": None,
        "deleted_at": datetime.now(UTC), "anonymized_at": None,
    })
    oauth_repo.create_local_email = AsyncMock()
    oauth_repo.restore = AsyncMock(return_value=True)

    svc = _make_service(oauth_repo, sessions_repo, redis_mock)
    result = await svc.verify_email_code(session_id="s", code="123456", ip=None, user_agent=None)

    assert result["access_token"]
    oauth_repo.restore.assert_awaited_once_with(42)


@pytest.mark.asyncio
async def test_verify_email_code_active_account_not_restored(sessions_repo, redis_mock):
    from app.utils import security

    req = {"email": "u@e.com", "code_hash": security.hash_token("123456"),
           "attempts": 0, "device_id": None, "platform": None}
    redis_mock.get = AsyncMock(return_value=json.dumps(req))
    redis_mock.delete = AsyncMock()
    redis_mock.pipeline = AsyncMock()
    redis_mock.smembers = AsyncMock(return_value=set())

    oauth_repo = MagicMock()
    oauth_repo.get_local_by_email = AsyncMock(return_value={
        "id": 42, "provider": "local", "provider_user_id": "u@e.com", "platform": "local",
        "email": "u@e.com", "full_name": None, "phone": None,
        "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.create_local_email = AsyncMock()
    oauth_repo.restore = AsyncMock()

    svc = _make_service(oauth_repo, sessions_repo, redis_mock)
    await svc.verify_email_code(session_id="s", code="123456", ip=None, user_agent=None)

    oauth_repo.restore.assert_not_awaited()


# --- SQL репозитория ---

def test_soft_delete_sql_only_touches_active_rows():
    src = inspect.getsource(OAuthIdentityRepository.soft_delete)
    assert "SET deleted_at = NOW()" in src
    assert "WHERE id = $1 AND deleted_at IS NULL" in src  # идемпотентность
    assert "RETURNING deleted_at" in src


def test_restore_sql_refuses_anonymized():
    src = inspect.getsource(OAuthIdentityRepository.restore)
    assert "SET deleted_at = NULL" in src
    assert "anonymized_at IS NULL" in src


def test_anonymize_sql_clears_pii_and_tombstones_key():
    src = inspect.getsource(OAuthIdentityRepository.anonymize_expired)
    # Именно зануление, а не просто упоминание поля где-нибудь в докстринге.
    nulled = set(re.findall(r"(\w+)\s*=\s*NULL", src))
    for field in ("full_name", "phone", "email",
                  "delivery_address", "delivery_geo",
                  "access_token", "refresh_token", "id_token"):
        assert field in nulled, field
    assert "provider_user_id = 'deleted:' || id" in src
    assert "anonymized_at    = NOW()" in src
    assert "deleted_at < NOW() - make_interval(days => $1)" in src
    assert "anonymized_at IS NULL" in src


# --- Миграция ---

def test_migration_119_adds_columns_and_index():
    with open("migrations/119_customer_account_deletion.sql", encoding="utf-8") as f:
        sql = f.read()
    assert "ADD COLUMN IF NOT EXISTS deleted_at" in sql
    assert "ADD COLUMN IF NOT EXISTS anonymized_at" in sql
    assert "idx_oauth_accounts_pending_anonymize" in sql
    assert "WHERE deleted_at IS NOT NULL AND anonymized_at IS NULL" in sql
