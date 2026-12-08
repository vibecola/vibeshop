"""Антиспам писем и атомарный лимит попыток в смене почты.

Тот же контракт, что у [[RegistrationService]] и мобильного входа по коду:
слот отправки занимается SET NX, попытка ввода кода списывается INCR отдельного
ключа ДО сверки — read-modify-write через JSON обходится параллельными
запросами.
"""
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.exceptions import ForbiddenError, UserNotFound
from app.services.email_change import EmailChangeService
from app.utils import security


def _svc(user=None, **redis_overrides):
    user_repo = MagicMock()
    user_repo.get_by_id = AsyncMock(return_value=user or {"id": 1, "email": None})
    user_repo.email_exists = AsyncMock(return_value=False)
    user_repo.update_email = AsyncMock()

    redis = MagicMock()
    redis.get = AsyncMock(return_value=None)
    redis.set = AsyncMock()
    redis.set_nx = AsyncMock(return_value=True)
    redis.ttl = AsyncMock(return_value=0)
    redis.incr = AsyncMock(return_value=1)
    redis.expire = AsyncMock()
    redis.delete = AsyncMock()
    for name, value in redis_overrides.items():
        getattr(redis, name).return_value = value

    return EmailChangeService(user_repo, redis), redis


def _pending(code="123456"):
    return json.dumps({"new_email": "new@e.com", "code_hash": security.hash_token(code)})


@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
async def test_request_claims_send_slot_by_recipient(mock_mail):
    service, redis = _svc()

    await service.request_change(1, "New@E.com")

    redis.set_nx.assert_awaited_once()
    # ключ по адресу получателя, а не по user_id: спам-цель — чужой ящик
    assert redis.set_nx.await_args.args[0] == "email_change:cooldown:new@e.com"
    assert redis.set_nx.await_args.kwargs["ex"] == 60


@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
async def test_request_throttled_when_slot_taken(mock_mail):
    service, redis = _svc(set_nx=False, ttl=30)

    with pytest.raises(HTTPException) as exc:
        await service.request_change(1, "new@e.com")

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "30"
    redis.set.assert_not_awaited()
    mock_mail.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_wrong_code_counts_attempt_atomically():
    service, redis = _svc(get=_pending())

    with pytest.raises(HTTPException) as exc:
        await service.confirm_change(1, "000000")

    assert exc.value.status_code == 400
    redis.incr.assert_awaited_once_with("email_change:attempts:1")
    redis.set.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_exhausted_attempts_burns_request():
    """Сверх лимита запрос сжигается целиком — даже с верным кодом."""
    service, redis = _svc(get=_pending())
    redis.incr.return_value = service.MAX_ATTEMPTS + 1

    with pytest.raises(HTTPException) as exc:
        await service.confirm_change(1, "123456")

    assert exc.value.status_code == 429
    redis.delete.assert_awaited_once_with("email_change:1", "email_change:attempts:1")
    service.user_repo.update_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_returns_503_when_counter_unavailable():
    service, redis = _svc(get=_pending())
    redis.incr.return_value = None

    with pytest.raises(HTTPException) as exc:
        await service.confirm_change(1, "123456")

    assert exc.value.status_code == 503
    service.user_repo.update_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_correct_code_updates_email_and_clears_keys():
    service, redis = _svc(get=_pending())

    result = await service.confirm_change(1, "123456")

    assert result == "new@e.com"
    service.user_repo.update_email.assert_awaited_once_with(1, "new@e.com")
    redis.delete.assert_awaited_with("email_change:1", "email_change:attempts:1")


# --- Привязка почты администратором ------------------------------------------
#
# У той же почты появился второй хозяин: админ из админки. Проверки занятости и
# «того же адреса» он обязан проходить те же, что человек, а вот код, письмо и
# антиспам — не его путь: подтверждать владение чужим ящиком ему нечем.

ADMIN = {"id": 9, "user_type": "admin"}


@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
@patch("app.services.mail.send_email_change_code", new_callable=AsyncMock)
async def test_admin_binds_email_without_code_or_letter(mock_change, mock_confirm):
    """Главное отличие от пути человека: ни кода в Redis, ни письма."""
    service, redis = _svc()

    result = await service.set_by_admin(1, "new@e.com", ADMIN)

    assert result == "new@e.com"
    service.user_repo.update_email.assert_awaited_once_with(1, "new@e.com")
    redis.set.assert_not_awaited()
    redis.set_nx.assert_not_awaited()
    mock_confirm.assert_not_awaited()
    mock_change.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_bind_rejects_email_of_another_account():
    """Почта служит логином: занятый адрес развёл бы два входа в один."""
    service, _ = _svc()
    service.user_repo.email_exists.return_value = True

    with pytest.raises(HTTPException) as exc:
        await service.set_by_admin(1, "taken@e.com", ADMIN)

    assert exc.value.status_code == 409
    service.user_repo.update_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_bind_checks_occupancy_excluding_this_user():
    """Свой же адрес у соседнего регистра не должен читаться как занятый."""
    service, _ = _svc(user={"id": 1, "email": "old@e.com"})

    await service.set_by_admin(1, "new@e.com", ADMIN)

    service.user_repo.email_exists.assert_awaited_once_with(
        "new@e.com", exclude_user_id=1
    )


@pytest.mark.asyncio
async def test_admin_bind_same_email_writes_nothing():
    """Нажатие «Сохранить» без правки — не ошибка и не запись в базу."""
    service, _ = _svc(user={"id": 1, "email": "same@e.com"})

    result = await service.set_by_admin(1, "Same@E.com".lower(), ADMIN)

    assert result == "same@e.com"
    service.user_repo.update_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_bind_refuses_deleted_account():
    """Иначе адрес остался бы занят учёткой, в которую уже не войти."""
    service, _ = _svc(user={"id": 1, "email": None, "deleted_at": "2026-01-01"})

    with pytest.raises(HTTPException) as exc:
        await service.set_by_admin(1, "new@e.com", ADMIN)

    assert exc.value.status_code == 404
    service.user_repo.update_email.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_bind_refuses_missing_account():
    service, _ = _svc()
    service.user_repo.get_by_id.side_effect = UserNotFound("нет такого")

    with pytest.raises(HTTPException) as exc:
        await service.set_by_admin(1, "new@e.com", ADMIN)

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_admin_bind_is_closed_to_non_admins():
    """Сервис зовут не только из админского роутера: гейт стоит и здесь."""
    service, _ = _svc()

    with pytest.raises(ForbiddenError):
        await service.set_by_admin(1, "new@e.com", {"id": 2, "user_type": "company"})

    service.user_repo.update_email.assert_not_awaited()
