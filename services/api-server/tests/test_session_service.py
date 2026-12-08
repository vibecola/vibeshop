import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.config import settings
from app.services.sessions import SessionService


@pytest.fixture
def repo():
    r = MagicMock()
    r.create = AsyncMock(return_value=1)
    r.get_by_token_hash = AsyncMock()
    r.revoke = AsyncMock()
    r.mark_rotated = AsyncMock()
    r.revoke_family = AsyncMock()
    r.update_last_used = AsyncMock()
    return r


@pytest.fixture
def redis():
    r = AsyncMock()
    r.set = AsyncMock()
    r.get = AsyncMock(return_value=None)
    r.delete = AsyncMock()
    r.zadd_pruned = AsyncMock()
    r.zrem = AsyncMock()
    r.zmembers = AsyncMock(return_value=[])
    return r


@pytest.fixture
def user():
    return {"id": 1, "username": "alice", "user_type": "specialist"}


@pytest.mark.asyncio
async def test_create_session_pair_returns_tokens(repo, redis, user):
    svc = SessionService(repo, redis)
    access, refresh = await svc.create_session_pair(user, ip="1.2.3.4", user_agent="UA")
    assert len(access) >= 40
    assert len(refresh) >= 80
    repo.create.assert_called_once()
    redis.set.assert_called_once()


@pytest.mark.asyncio
async def test_create_session_pair_stores_user_data_in_redis(repo, redis, user):
    svc = SessionService(repo, redis)
    access, _ = await svc.create_session_pair(user, ip=None, user_agent=None)
    call_args = redis.set.call_args
    key = call_args[0][0]
    value = json.loads(call_args[0][1])
    assert key == f"session:{access}"
    assert value["id"] == 1
    assert value["username"] == "alice"
    assert value["user_type"] == "specialist"


@pytest.mark.asyncio
async def test_create_session_pair_stores_company_id_when_available(repo, redis):
    user = {"id": 2, "username": "vendor", "user_type": "company", "company_id": 22}
    svc = SessionService(repo, redis)
    await svc.create_session_pair(user, ip=None, user_agent=None)
    value = json.loads(redis.set.call_args[0][1])
    assert value["company_id"] == 22


@pytest.mark.asyncio
async def test_revoke_session_deletes_redis_key(repo, redis):
    repo.get_by_token_hash.return_value = None
    svc = SessionService(repo, redis)
    await svc.revoke_session(access_token_raw="some_token", refresh_token_raw=None)
    redis.delete.assert_called_with("session:some_token")


@pytest.mark.asyncio
async def test_reuse_revokes_only_the_family_of_the_presented_token(repo, redis):
    """Кража снимает цепочку предъявленного токена, а не всё, что есть у человека.

    Отзыв по `user_id` разлогинивал телефон и второй браузер за то, что сюда
    пришёл токен старше окна снисхождения. Для этого не нужен вор: у второго
    браузера свои куки, и после долгого простоя он приходит с токеном,
    ротированным ещё вчера.
    """
    # rotated_at=None — отозван не ротацией (logout или прошлый каскад).
    # Окно снисхождения на такие токены не распространяется.
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": True, "rotated_at": None,
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    redis.zmembers.return_value = ["access1", "access2"]
    svc = SessionService(repo, redis)
    with pytest.raises(HTTPException) as exc:
        await svc.refresh("stolen_token", "1.2.3.4", "UA", pool=MagicMock())
    assert exc.value.status_code == 401
    repo.revoke_family.assert_called_once_with("fam-1")
    redis.zmembers.assert_called_once_with("session_family:fam-1")
    deleted_keys = redis.delete.call_args_list[0][0]
    assert set(deleted_keys) == {"session:access1", "session:access2"}
    redis.delete.assert_any_call("session_family:fam-1")


@pytest.mark.asyncio
async def test_revoke_session_removes_from_family_index(repo, redis):
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": False, "family_id": "fam-1",
    }
    svc = SessionService(repo, redis)
    await svc.revoke_session(access_token_raw="some_token", refresh_token_raw="ref")
    redis.delete.assert_called_with("session:some_token")
    redis.zrem.assert_called_once_with("session_family:fam-1", "some_token")


@pytest.mark.asyncio
async def test_each_login_starts_its_own_family(repo, redis, user):
    """Вход — начало новой цепочки: иначе отзыв одной снял бы и все прежние."""
    svc = SessionService(repo, redis)

    await svc.create_session_pair(user, ip=None, user_agent=None)
    first = repo.create.call_args.kwargs["family_id"]
    await svc.create_session_pair(user, ip=None, user_agent=None)
    second = repo.create.call_args.kwargs["family_id"]

    assert first and second
    assert first != second


@pytest.mark.asyncio
async def test_session_index_entry_expires_with_access_token(repo, redis, user):
    """Член индекса живёт ровно столько же, сколько сам access-токен, а запись
    нового выметает истёкшие — иначе индекс копил бы мусор на каждой ротации."""
    svc = SessionService(repo, redis)
    access, _ = await svc.create_session_pair(user, ip=None, user_agent=None)
    ttl = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    family = repo.create.call_args.kwargs["family_id"]

    kwargs = redis.zadd_pruned.call_args.kwargs
    args = redis.zadd_pruned.call_args.args
    assert args[0] == f"session_family:{family}"
    assert args[1] == access
    assert kwargs["ex"] == ttl
    # score — момент истечения, отсекаем всё, что истекло к «сейчас».
    assert kwargs["score"] == pytest.approx(kwargs["prune_below"] + ttl)


@pytest.mark.asyncio
async def test_refresh_expired_token(repo, redis):
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": False, "rotated_at": None,
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) - timedelta(seconds=1),
    }
    svc = SessionService(repo, redis)
    with pytest.raises(HTTPException) as exc:
        await svc.refresh("expired", "1.2.3.4", "UA", pool=MagicMock())
    assert exc.value.status_code == 401
    repo.revoke_family.assert_not_called()


@pytest.fixture
def pool():
    """Пул, из которого UserRepository достаёт пользователя при ротации."""
    p = MagicMock()
    p.fetchrow = AsyncMock(
        return_value={"id": 1, "username": "alice", "user_type": "specialist"}
    )
    return p


@pytest.mark.asyncio
async def test_refresh_race_within_grace_returns_new_pair(repo, redis, pool):
    """Вторая вкладка приходит с токеном, который ротировали секунду назад.

    Это гонка, а не кража: каскад здесь разлогинивал человека на всех
    устройствах за то, что у него открыто две вкладки.
    """
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": True,
        "rotated_at": datetime.now(UTC) - timedelta(seconds=1),
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    svc = SessionService(repo, redis)

    access, refresh = await svc.refresh("stale_but_honest", "1.2.3.4", "UA", pool)

    assert len(access) >= 40
    assert len(refresh) >= 80
    repo.revoke_family.assert_not_called()
    redis.zmembers.assert_not_called()


@pytest.mark.asyncio
async def test_race_within_grace_stays_in_the_same_family(repo, redis, pool):
    """Прощённая гонка — та же цепочка, а не новая.

    Новая означала бы, что цепочку одного устройства нельзя отозвать целиком:
    после каждой гонки от неё оставался бы живой хвост под другим номером.
    """
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": True,
        "rotated_at": datetime.now(UTC) - timedelta(seconds=1),
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    svc = SessionService(repo, redis)

    await svc.refresh("stale_but_honest", "1.2.3.4", "UA", pool)

    assert repo.create.call_args.kwargs["family_id"] == "fam-1"


@pytest.mark.asyncio
async def test_refresh_reuse_after_grace_expires(repo, redis, pool):
    """За пределами окна тот же токен снова означает кражу."""
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": True,
        "rotated_at": datetime.now(UTC)
        - timedelta(seconds=settings.REFRESH_REUSE_GRACE_SECONDS + 1),
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    svc = SessionService(repo, redis)

    with pytest.raises(HTTPException) as exc:
        await svc.refresh("stolen_token", "1.2.3.4", "UA", pool)

    assert exc.value.status_code == 401
    repo.revoke_family.assert_called_once_with("fam-1")


@pytest.mark.asyncio
async def test_refresh_marks_rotation_not_plain_revoke(repo, redis, pool):
    """Ротация обязана ставить отметку времени: без неё следующий запрос той же
    вкладки не отличить от кражи, и окно снисхождения не сработает ни разу."""
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": False, "rotated_at": None,
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    svc = SessionService(repo, redis)

    await svc.refresh("valid_token", "1.2.3.4", "UA", pool)

    repo.mark_rotated.assert_called_once_with(5)
    repo.revoke.assert_not_called()


@pytest.mark.asyncio
async def test_rotation_stays_in_the_same_family(repo, redis, pool):
    """Новая пара продолжает цепочку старой: по ней и отзывают при краже."""
    repo.get_by_token_hash.return_value = {
        "id": 5, "user_id": 1, "is_revoked": False, "rotated_at": None,
        "family_id": "fam-1",
        "expires_at": datetime.now(UTC) + timedelta(days=1),
    }
    svc = SessionService(repo, redis)

    await svc.refresh("valid_token", "1.2.3.4", "UA", pool)

    assert repo.create.call_args.kwargs["family_id"] == "fam-1"
