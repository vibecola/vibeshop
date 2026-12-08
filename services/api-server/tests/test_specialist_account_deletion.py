"""Удаление специалиста админом — это удаление аккаунта, а не одной карточки.

Пометка одной карточки (`specialists.deleted_at`) оставляла живого пользователя
без профиля: вход проходил, кабинет уводил в мастер настройки, который нельзя
закончить, а грейс и зачистка такого аккаунта не касались вовсе.
"""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.exceptions import ForbiddenError
from app.models import UserType
from app.routers import specialists as specialists_router
from app.services.users import UserService

ADMIN = {"id": 1, "user_type": "admin"}
DELETED_AT = datetime(2026, 10, 7, tzinfo=UTC)


def _service(card={"user_id": 13}, deleted_at=None):
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.pool.fetchrow = AsyncMock(return_value=card)
    repo.soft_delete = AsyncMock(return_value=True)
    repo.get_deleted_at = AsyncMock(side_effect=[deleted_at, DELETED_AT])
    return UserService(repo), repo


@pytest.mark.asyncio
async def test_admin_delete_retires_the_account_like_self_delete():
    service, repo = _service()
    with (
        patch.object(UserService, "_profile_ids", AsyncMock(return_value=(None, 4))),
        patch("app.services.users.ts_sync.schedule") as schedule,
        patch("app.services.users.retire_account_content", MagicMock()) as retire,
        patch("app.services.users.record_user_activity", AsyncMock()) as activity,
    ):
        assert await service.delete_specialist_account(4, ADMIN) == DELETED_AT

    # Отметка ставится на пользователя: по ней считают грейс вход и зачистка.
    repo.soft_delete.assert_awaited_once_with(13)
    assert retire.call_args.kwargs["specialist_id"] == 4
    schedule.assert_called_once()
    assert activity.await_args.kwargs["actor_user_id"] == ADMIN["id"]
    assert activity.await_args.kwargs["specialist_id"] == 4
    assert activity.await_args.kwargs["metadata"]["user_type"] == UserType.SPECIALIST


@pytest.mark.asyncio
async def test_card_without_user_is_left_to_the_caller():
    """Карточку, заведённую админом без пользователя, удаляет прежний путь."""
    service, repo = _service(card={"user_id": None})
    assert await service.delete_specialist_account(4, ADMIN) is None
    repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_or_already_deleted_card_is_404():
    service, repo = _service(card=None)
    with pytest.raises(HTTPException) as exc:
        await service.delete_specialist_account(999, ADMIN)
    assert exc.value.status_code == 404
    repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_already_deleted_account_is_409():
    service, repo = _service(deleted_at=DELETED_AT)
    with pytest.raises(HTTPException) as exc:
        await service.delete_specialist_account(4, ADMIN)
    assert exc.value.status_code == 409
    repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_admin_deletes_specialist_account():
    service, repo = _service()
    with pytest.raises(ForbiddenError):
        await service.delete_specialist_account(4, {"id": 13, "user_type": "specialist"})
    repo.soft_delete.assert_not_awaited()


# --- Ручка ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_route_does_not_stamp_the_card_when_the_account_was_retired():
    """Карточка остаётся нетронутой: восстановление возвращает её как была."""
    cards = MagicMock()
    cards.delete_specialist = AsyncMock()
    users = MagicMock()
    users.delete_specialist_account = AsyncMock(return_value=DELETED_AT)

    await specialists_router.delete_specialist(4, cards, users, ADMIN)

    users.delete_specialist_account.assert_awaited_once_with(4, ADMIN)
    cards.delete_specialist.assert_not_awaited()


@pytest.mark.asyncio
async def test_route_soft_deletes_a_card_that_has_no_user():
    cards = MagicMock()
    cards.delete_specialist = AsyncMock()
    users = MagicMock()
    users.delete_specialist_account = AsyncMock(return_value=None)

    await specialists_router.delete_specialist(4, cards, users, ADMIN)

    cards.delete_specialist.assert_awaited_once_with(4)
