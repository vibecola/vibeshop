import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.services.oauth import OAuthService
from app.utils import security


def _svc(redis, oauth_repo=None, session_repo=None):
    oauth_repo = oauth_repo or MagicMock()
    session_repo = session_repo or MagicMock()
    session_repo.create = AsyncMock(return_value=1)
    session_repo.revoke_for_device = AsyncMock(return_value=[])
    return OAuthService(
        vk_client_ios=MagicMock(), vk_client_android=MagicMock(),
        oauth_repo=oauth_repo, oauth_session_repo=session_repo, redis=redis,
    )


def _redis(**overrides):
    """Redis-мок с «всё разрешено» по умолчанию: слот отправки свободен
    (SET NX проходит), счётчик попыток на первой попытке."""
    redis = AsyncMock()
    redis.set = AsyncMock()
    redis.set_nx = AsyncMock(return_value=True)
    redis.ttl = AsyncMock(return_value=0)
    redis.incr = AsyncMock(return_value=1)
    redis.expire = AsyncMock()
    redis.delete = AsyncMock()
    for name, value in overrides.items():
        setattr(redis, name, value)
    return redis


def _req(code="111111", **extra):
    return json.dumps({
        "email": "u@e.com", "code_hash": security.hash_token(code),
        "device_id": None, "platform": None, **extra,
    })


@pytest.mark.asyncio
async def test_request_email_login_stores_code_and_sends_mail():
    redis = _redis()
    svc = _svc(redis)

    with patch("app.services.oauth.mail.send_magic_login_code", new=AsyncMock()) as send:
        result = await svc.request_email_login(
            email="User@Example.com", device_id="d1", platform="ios",
            ip="1.2.3.4", user_agent="UA",
        )
        # let the fire-and-forget task run
        import asyncio
        await asyncio.sleep(0)

    assert "session_id" in result and result["expires_in"] > 0
    assert result["retry_after"] == 60
    assert "interval" not in result

    stored = json.loads(redis.set.await_args_list[0].args[1])
    assert stored["email"] == "user@example.com"
    assert "code_hash" in stored
    # счётчик попыток больше не живёт в JSON — он отдельный атомарный ключ
    assert "attempts" not in stored

    send.assert_awaited_once()
    assert send.await_args.args[0] == "user@example.com"
    code_sent = send.await_args.args[1]
    assert len(code_sent) == 6 and code_sent.isdigit()
    assert security.hash_token(code_sent) == stored["code_hash"]


@pytest.mark.asyncio
async def test_request_email_login_claims_cooldown_slot_atomically():
    """Слот занимается через SET NX, а не парой ttl+set: иначе параллельные
    запросы все видят пустой TTL и все проходят."""
    redis = _redis()
    svc = _svc(redis)

    with patch("app.services.oauth.mail.send_magic_login_code", new=AsyncMock()):
        await svc.request_email_login(
            email="user@example.com", device_id=None, platform=None,
            ip=None, user_agent=None,
        )
        import asyncio
        await asyncio.sleep(0)

    redis.set_nx.assert_awaited_once()
    key, value = redis.set_nx.await_args.args[0], redis.set_nx.await_args.args[1]
    assert key.startswith("magic_auth:cooldown:")
    assert redis.set_nx.await_args.kwargs["ex"] == 60
    assert value == "1"
    # cooldown-ключ обычным set не пишется — только SET NX
    assert all(
        not c.args[0].startswith("magic_auth:cooldown:")
        for c in redis.set.await_args_list
    )


@pytest.mark.asyncio
async def test_request_email_login_throttled_when_slot_taken():
    redis = _redis(set_nx=AsyncMock(return_value=False), ttl=AsyncMock(return_value=42))
    svc = _svc(redis)

    with patch("app.services.oauth.mail.send_magic_login_code", new=AsyncMock()) as send:
        with pytest.raises(HTTPException) as exc:
            await svc.request_email_login(
                email="user@example.com", device_id=None, platform=None,
                ip=None, user_agent=None,
            )

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "42"
    redis.set.assert_not_awaited()  # ни кода, ни письма
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_request_email_login_throttled_reports_min_delay_on_expired_ttl():
    """Ключ истёк между SET NX и TTL — отдаём 1 секунду, а не отрицательный TTL."""
    redis = _redis(set_nx=AsyncMock(return_value=False), ttl=AsyncMock(return_value=-2))
    svc = _svc(redis)

    with patch("app.services.oauth.mail.send_magic_login_code", new=AsyncMock()):
        with pytest.raises(HTTPException) as exc:
            await svc.request_email_login(
                email="user@example.com", device_id=None, platform=None,
                ip=None, user_agent=None,
            )

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "1"


@pytest.mark.asyncio
async def test_request_email_login_logs_code_in_dev():
    from app.config import settings

    redis = _redis()
    svc = _svc(redis)

    with patch.object(settings, "ENV", "dev"), \
         patch("app.services.oauth.mail.send_magic_login_code", new=AsyncMock()), \
         patch("app.services.oauth.logger") as mock_logger:
        await svc.request_email_login(
            email="user@example.com", device_id=None, platform=None,
            ip=None, user_agent=None,
        )
        import asyncio
        await asyncio.sleep(0)

    stored = json.loads(redis.set.await_args_list[0].args[1])
    dev_calls = [c.args[0] for c in mock_logger.info.call_args_list if "[DEV]" in c.args[0]]
    assert len(dev_calls) == 1
    logged_code = dev_calls[0].rsplit(":", 1)[1].strip()
    assert security.hash_token(logged_code) == stored["code_hash"]


@pytest.mark.asyncio
async def test_request_email_login_does_not_log_code_in_prod():
    from app.config import settings

    redis = _redis()
    svc = _svc(redis)

    with patch.object(settings, "ENV", "production"), \
         patch("app.services.oauth.mail.send_magic_login_code", new=AsyncMock()), \
         patch("app.services.oauth.logger") as mock_logger:
        await svc.request_email_login(
            email="user@example.com", device_id=None, platform=None,
            ip=None, user_agent=None,
        )
        import asyncio
        await asyncio.sleep(0)

    assert not any("[DEV]" in c.args[0] for c in mock_logger.info.call_args_list)


@pytest.mark.asyncio
async def test_verify_missing_request_raises_404():
    redis = _redis(get=AsyncMock(return_value=None))
    svc = _svc(redis)
    with pytest.raises(HTTPException) as exc:
        await svc.verify_email_code(session_id="gone", code="123456", ip=None, user_agent=None)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_verify_wrong_code_counts_attempt_atomically_and_raises_400():
    redis = _redis(get=AsyncMock(return_value=_req()))
    svc = _svc(redis)

    with pytest.raises(HTTPException) as exc:
        await svc.verify_email_code(session_id="s", code="999999", ip=None, user_agent=None)

    assert exc.value.status_code == 400
    # счётчик — INCR отдельного ключа, а не перезапись JSON (read-modify-write
    # обходится параллельными запросами)
    redis.incr.assert_awaited_once_with("magic_auth:attempts:s")
    redis.set.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_counts_attempt_before_comparing_code():
    """Попытка списывается до сверки — иначе пачка параллельных запросов
    успевает сравнить свои варианты, потратив одну попытку на всех."""
    order = []
    redis = _redis(get=AsyncMock(return_value=_req()))
    redis.incr = AsyncMock(side_effect=lambda k: (order.append("incr"), 1)[1])
    svc = _svc(redis)

    cmp_spy = lambda v: order.append("cmp") or "x"  # noqa: E731
    with patch("app.services.oauth.security.hash_token", side_effect=cmp_spy):
        with pytest.raises(HTTPException):
            await svc.verify_email_code(session_id="s", code="999999", ip=None, user_agent=None)

    assert order.index("incr") < order.index("cmp")


@pytest.mark.asyncio
async def test_verify_exhausted_attempts_deletes_request_and_raises_429():
    redis = _redis(get=AsyncMock(return_value=_req()), incr=AsyncMock(return_value=6))
    svc = _svc(redis)

    with pytest.raises(HTTPException) as exc:
        await svc.verify_email_code(session_id="s", code="999999", ip=None, user_agent=None)

    assert exc.value.status_code == 429
    redis.delete.assert_awaited_once_with("magic_auth:req:s", "magic_auth:attempts:s")


@pytest.mark.asyncio
async def test_verify_correct_code_rejected_after_limit_exhausted():
    """Верный код, пришедший сверх лимита, тоже сжигает запрос — иначе
    параллельный перебор награждался бы за угаданный вариант."""
    redis = _redis(get=AsyncMock(return_value=_req("123456")), incr=AsyncMock(return_value=6))
    svc = _svc(redis)

    with pytest.raises(HTTPException) as exc:
        await svc.verify_email_code(session_id="s", code="123456", ip=None, user_agent=None)

    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_verify_returns_503_when_counter_unavailable():
    """Redis лёг — считать попытки нечем, значит проверять код нельзя."""
    redis = _redis(get=AsyncMock(return_value=_req()), incr=AsyncMock(return_value=None))
    svc = _svc(redis)

    with pytest.raises(HTTPException) as exc:
        await svc.verify_email_code(session_id="s", code="111111", ip=None, user_agent=None)

    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_verify_correct_code_new_account_mints_tokens():
    redis = _redis(get=AsyncMock(return_value=_req("123456")))
    redis.pipeline = AsyncMock()

    oauth_repo = MagicMock()
    oauth_repo.get_local_by_email = AsyncMock(return_value=None)
    oauth_repo.create_local_email = AsyncMock(return_value={
        "id": 42, "provider": "local", "provider_user_id": "u@e.com",
        "platform": "local", "email": "u@e.com",
        "full_name": None, "phone": None,
    })
    svc = _svc(redis, oauth_repo=oauth_repo)

    result = await svc.verify_email_code(session_id="s", code="123456", ip="1.2.3.4", user_agent="UA")

    assert result["is_new"] is True
    assert result["access_token"] and result["refresh_token"]
    assert result["user"]["email"] == "u@e.com"
    oauth_repo.create_local_email.assert_awaited_once_with("u@e.com")
    # код одноразовый: снимается вместе со счётчиком попыток
    redis.delete.assert_awaited_once_with("magic_auth:req:s", "magic_auth:attempts:s")


@pytest.mark.asyncio
async def test_verify_correct_code_existing_account_reused():
    redis = _redis(get=AsyncMock(return_value=_req("123456")))
    redis.pipeline = AsyncMock()

    oauth_repo = MagicMock()
    oauth_repo.get_local_by_email = AsyncMock(return_value={
        "id": 7, "provider": "local", "provider_user_id": "olduser",
        "platform": "local", "email": "u@e.com",
        "full_name": "Ivan", "phone": None, "deleted_at": None, "anonymized_at": None,
    })
    oauth_repo.create_local_email = AsyncMock()
    svc = _svc(redis, oauth_repo=oauth_repo)

    result = await svc.verify_email_code(session_id="s", code="123456", ip=None, user_agent=None)

    assert result["is_new"] is False
    oauth_repo.create_local_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_correct_code_revokes_existing_device_session():
    redis = _redis(get=AsyncMock(
        return_value=_req("123456", device_id="dev-1", platform="ios")
    ))
    redis.pipeline = AsyncMock()
    redis.smembers = AsyncMock(return_value=set())

    oauth_repo = MagicMock()
    oauth_repo.get_local_by_email = AsyncMock(return_value={
        "id": 7, "provider": "local", "provider_user_id": "u@e.com",
        "platform": "local", "email": "u@e.com",
        "full_name": None, "phone": None, "deleted_at": None, "anonymized_at": None,
    })
    session_repo = MagicMock()
    session_repo.create = AsyncMock(return_value=1)
    session_repo.revoke_for_device = AsyncMock(return_value=["old-hash"])
    svc = _svc(redis, oauth_repo=oauth_repo, session_repo=session_repo)

    await svc.verify_email_code(session_id="s", code="123456", ip=None, user_agent=None)

    session_repo.revoke_for_device.assert_awaited_once_with(7, "dev-1")


@pytest.mark.asyncio
async def test_verify_correct_code_resurrects_soft_deleted_account():
    redis = _redis(get=AsyncMock(return_value=_req("123456")))
    redis.pipeline = AsyncMock()

    oauth_repo = MagicMock()
    oauth_repo.get_local_by_email = AsyncMock(return_value={
        "id": 42, "provider": "local", "provider_user_id": "u@e.com",
        "platform": "local", "email": "u@e.com", "full_name": None, "phone": None,
        "deleted_at": "2026-01-01T00:00:00+00:00", "anonymized_at": None,
    })
    oauth_repo.create_local_email = AsyncMock()
    oauth_repo.restore = AsyncMock(return_value=True)
    svc = _svc(redis, oauth_repo=oauth_repo)

    result = await svc.verify_email_code(session_id="s", code="123456", ip=None, user_agent=None)

    assert result["access_token"]
    oauth_repo.restore.assert_awaited_once_with(42)
