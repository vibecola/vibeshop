"""Удаление аккаунта компании: заказы отменяются, админ удаляет тем же путём."""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.exceptions import ForbiddenError
from app.services.users import UserService

ADMIN = {"id": 1, "user_type": "admin"}
DELETED_AT = datetime(2026, 9, 19, tzinfo=UTC)


def _service(company_user_id=36, deleted_at=None):
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.pool.fetchval = AsyncMock(return_value=company_user_id)
    repo.soft_delete = AsyncMock(return_value=True)
    repo.get_deleted_at = AsyncMock(side_effect=[deleted_at, DELETED_AT])
    return UserService(repo), repo


@pytest.mark.asyncio
async def test_admin_delete_cancels_orders_and_retires_content_like_self_delete():
    service, repo = _service()
    orders = MagicMock()
    orders.cancel_company_active_orders = AsyncMock(return_value=3)
    with (
        patch("app.services.users.OrdersRepository", return_value=orders),
        patch.object(UserService, "_profile_ids", AsyncMock(return_value=(17, None))),
        patch("app.services.users.ts_sync.schedule") as schedule,
        patch("app.services.users.retire_account_content", MagicMock()) as retire,
        patch("app.services.users.record_user_activity", AsyncMock()) as activity,
    ):
        assert await service.delete_company_account(17, ADMIN) == DELETED_AT

    repo.soft_delete.assert_awaited_once_with(36)
    # Автор отмены в истории — компания, а не админ.
    orders.cancel_company_active_orders.assert_awaited_once_with(company_id=17, user_id=36)
    assert retire.call_args.kwargs["company_id"] == 17
    schedule.assert_called_once()
    assert activity.await_args.kwargs["actor_user_id"] == ADMIN["id"]


@pytest.mark.asyncio
async def test_admin_delete_refuses_already_deleted_account():
    service, repo = _service(deleted_at=DELETED_AT)
    with pytest.raises(HTTPException) as exc:
        await service.delete_company_account(17, ADMIN)
    assert exc.value.status_code == 409
    repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_delete_unknown_company_is_404():
    service, repo = _service(company_user_id=None)
    with pytest.raises(HTTPException) as exc:
        await service.delete_company_account(999, ADMIN)
    assert exc.value.status_code == 404
    repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_admin_deletes_company_account():
    service, repo = _service()
    with pytest.raises(ForbiddenError):
        await service.delete_company_account(17, {"id": 36, "user_type": "company"})
    with pytest.raises(ForbiddenError):
        await service.company_active_orders(17, {"id": 36, "user_type": "company"})
    repo.soft_delete.assert_not_awaited()
