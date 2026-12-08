"""Экран «Пользователи»: список, карточка, начисление генераций.

Без БД: репозиторий подменён. Проверяется сборка ответа, доступ, границы
начисления и то, что ключ проводки опознаётся проверкой «Платежей» как ручная
правка, а не зачисление из ниоткуда.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.admin_app_users import AppUserGrantRequest
from app.repositories import admin_payments
from app.repositories.admin_app_users import (
    ADMIN_ADJUSTMENT_PREFIX,
    AccountGone,
    AdminAppUsersRepository,
)
from app.routers.admin_app_users import get_admin_app_users_service
from app.services.admin_app_users import AdminAppUsersService
from app.utils.admin_auth import require_admin

ADMIN = {"id": 7, "user_type": "admin"}
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=UTC)


def _account(**over) -> dict:
    return {
        "id": 437, "provider": "local", "email": "a@b.ru", "full_name": None, "phone": None,
        "balance": 29940, "reserved_balance": 0, "created_at": NOW, "deleted": False,
        "last_seen_at": NOW, "last_platform": "ios", **over,
    }


def _repo() -> MagicMock:
    repo = MagicMock()
    repo.list_accounts = AsyncMock(return_value=([{
        "id": 437, "provider": "local", "email": "a@b.ru", "full_name": None, "phone": None,
        "balance": 29940, "reserved_balance": 0, "generations": 3, "created_at": NOW,
        "deleted": False,
    }], 1))
    repo.get_account = AsyncMock(return_value=_account())
    repo.generation_stats = AsyncMock(return_value={
        "total": 3, "completed": 2, "failed": 1, "in_progress": 0, "first_at": NOW,
        "last_at": NOW, "avg_duration_seconds": 38.5, "spent": 10000, "peak_hour": 20,
    })
    repo.daily = AsyncMock(return_value=[{"day": NOW.date(), "total": 3, "failed": 1}])
    repo.recent_jobs = AsyncMock(return_value=[
        {"id": 1, "mode": "interior", "status": "completed", "title": "Гостиная · Лофт",
         "error_message": None, "cost_amount": 5000, "created_at": NOW,
         "started_at": NOW, "completed_at": NOW + timedelta(seconds=41),
         "thumbnail_url": None, "image_url": None},
        {"id": 2, "mode": "interior", "status": "failed", "title": None,
         "error_message": "таймаут", "cost_amount": 5000, "created_at": NOW,
         "started_at": None, "completed_at": NOW, "thumbnail_url": None, "image_url": None},
    ])
    repo.recent_transactions = AsyncMock(return_value=[])
    repo.grant = AsyncMock(return_value={
        "balance": 79940, "reserved_balance": 0, "amount": 50000, "transaction_id": 9,
        "repeated": False,
    })
    return repo


def _pricing(price: int | None = 5000) -> MagicMock:
    pricing = MagicMock()
    pricing.get_generation_price = AsyncMock(return_value=price)
    return pricing


def _grant(**over) -> AppUserGrantRequest:
    return AppUserGrantRequest(**{"amount": 50000, "reason": " сотрудник ", "request_key": "k" * 16, **over})


# ─── Сервис ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_card_counts_generations_left_and_job_durations():
    service = AdminAppUsersService(_repo(), _pricing())
    card = await service.card(437, 30)

    assert card.balance.generations_left == 5  # 299,40 ₽ при цене 50 ₽
    assert card.stats.peak_hour == 20
    assert card.jobs[0].duration_seconds == 41
    # У неудачной генерации длительности нет: «за 0 с» читалось бы как успех.
    assert card.jobs[1].duration_seconds is None


@pytest.mark.asyncio
async def test_card_survives_old_jobs_without_mode():
    repo = _repo()
    repo.recent_jobs.return_value[0]["mode"] = None
    card = await AdminAppUsersService(repo, _pricing()).card(437, 30)
    assert card.jobs[0].mode is None


@pytest.mark.asyncio
async def test_card_without_price_leaves_generations_unknown():
    card = await AdminAppUsersService(_repo(), _pricing(None)).card(437, 30)
    assert card.balance.generations_left is None


@pytest.mark.asyncio
async def test_generations_left_counts_only_available_money():
    repo = _repo()
    repo.get_account = AsyncMock(return_value=_account(balance=10000, reserved_balance=5000))
    card = await AdminAppUsersService(repo, _pricing()).card(437, 30)
    assert card.balance.generations_left == 1


@pytest.mark.asyncio
async def test_grant_adds_the_amount_and_strips_reason():
    service = AdminAppUsersService(_repo(), _pricing())
    result = await service.grant(437, _grant(), 7)

    kwargs = service.repo.grant.await_args.kwargs
    assert kwargs["amount"] == 50000
    assert kwargs["reason"] == "сотрудник"
    assert kwargs["admin_user_id"] == 7
    assert result.balance.generations_left == 15


@pytest.mark.asyncio
async def test_grant_goes_through_without_price():
    # Выдают деньги: цена нужна только подписи «сколько это генераций».
    service = AdminAppUsersService(_repo(), _pricing(None))
    result = await service.grant(437, _grant(), 7)
    assert service.repo.grant.await_args.kwargs["price"] is None
    assert result.balance.generations_left is None


@pytest.mark.parametrize(("raw", "short"), [
    ("GPTunnel /media/result code=1001: {'code': 1001, 'prompt': 'Edit', 'message': 'Sensitive content detected'}",
     "Нейросеть отклонила фото или запрос: недопустимое содержимое"),
    ("GPTunnel /media/result code=6: {'code': 6, 'message': 'Service on heavy load. Try again later.'}",
     "Нейросеть перегружена"),
    ("GPTunnel /media/result code=1: {'code': 1, 'message': 'Internal server error.'}",
     "Внутренняя ошибка нейросети"),
    ("GPTunnel /media/result code=42: {'code': 42, 'message': 'Quota'}", "Нейросеть вернула ошибку (код 42)"),
    ("GPTunnel задача 6a5ccfc55110fe000172591e не завершилась за 180.0s", "Нейросеть не ответила вовремя"),
    ("Сетевая ошибка GPTunnel /media/result: ", "Сбой сети при обращении к нейросети"),
    ("Redirect response '302 Found' for url 'https://x'\nRedirect location: 'https://y'",
     "Сбой сети при обращении к нейросети"),
    ("Результат генерации недоступен (истёк срок хранения)", "Результат генерации недоступен (истёк срок хранения)"),
    ("KeyError: 'url'", "Ошибка генерации"),
])
def test_short_error_hides_provider_payload(raw, short):
    from app.services.admin_app_users import short_error

    assert short_error(raw) == short


@pytest.mark.asyncio
async def test_card_keeps_raw_error_beside_the_short_one():
    repo = _repo()
    raw = "GPTunnel /media/result code=6: {'message': 'Service on heavy load.'}"
    repo.recent_jobs.return_value[1]["error_message"] = raw
    card = await AdminAppUsersService(repo, _pricing()).card(437, 30)
    assert card.jobs[1].error_message == "Нейросеть перегружена"
    assert card.jobs[1].error_detail.startswith("GPTunnel /media/result")
    # Понятный текст второй раз не повторяется.
    assert card.jobs[0].error_detail is None


@pytest.mark.asyncio
async def test_grant_to_deleted_account_is_409_and_unknown_is_404():
    from fastapi import HTTPException

    repo = _repo()
    repo.grant = AsyncMock(side_effect=AccountGone())
    with pytest.raises(HTTPException) as exc:
        await AdminAppUsersService(repo, _pricing()).grant(437, _grant(), 7)
    assert exc.value.status_code == 409

    repo.grant = AsyncMock(return_value=None)
    with pytest.raises(HTTPException) as exc:
        await AdminAppUsersService(repo, _pricing()).grant(437, _grant(), 7)
    assert exc.value.status_code == 404


def test_grant_key_is_recognised_as_manual_adjustment_by_payments_checks():
    # Иначе каждое начисление сотруднику светилось бы в «Проблемах» как
    # зачисление без платежа.
    assert ADMIN_ADJUSTMENT_PREFIX == admin_payments._ADMIN_ADJUSTMENT_PREFIX


# ─── Поиск ────────────────────────────────────────────────────────────────────


def test_digits_search_matches_id_and_phone():
    where, params = AdminAppUsersRepository._filters("+7 (916) 123-45", None)
    assert "a.id = $2" in where
    assert params[1] == 791612345
    assert params[2] == "%791612345%"


def test_text_search_escapes_like_and_skips_id():
    where, params = AdminAppUsersRepository._filters("100%_off", "vk")
    assert params == ["vk", "%100\\%\\_off%"]
    assert "a.id" not in where


def test_huge_number_does_not_overflow_id():
    where, params = AdminAppUsersRepository._filters("1" * 25, None)
    assert "a.id" not in where


# ─── Ручки ────────────────────────────────────────────────────────────────────


@pytest.fixture
def service():
    svc = AdminAppUsersService(_repo(), _pricing())
    app.dependency_overrides[get_admin_app_users_service] = lambda: svc
    yield svc
    app.dependency_overrides.pop(get_admin_app_users_service, None)
    app.dependency_overrides.pop(require_admin, None)


async def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.mark.asyncio
async def test_endpoints_require_admin(service):
    async with await _client() as client:
        assert (await client.get("/api/admin/app-users")).status_code == 401
        resp = await client.post("/api/admin/app-users/437/grant", json={
            "amount": 5000, "reason": "x", "request_key": "k" * 16,
        })
        assert resp.status_code == 401
    service.repo.grant.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("user_type", ["company", "specialist"])
async def test_cabinet_roles_are_refused(service, user_type):
    """Вошедшая компания или специалист — не админ: ни чтения, ни начисления."""
    from app.utils import security

    app.dependency_overrides[security.get_current_user_optional] = lambda: {"id": 5, "user_type": user_type}
    try:
        async with await _client() as client:
            assert (await client.get("/api/admin/app-users")).status_code == 403
            assert (await client.get("/api/admin/app-users/437")).status_code == 403
            resp = await client.post("/api/admin/app-users/437/grant", json={
                "amount": 5000, "reason": "x", "request_key": "k" * 16,
            })
            assert resp.status_code == 403
    finally:
        app.dependency_overrides.pop(security.get_current_user_optional, None)
    service.repo.grant.assert_not_awaited()
    service.repo.list_accounts.assert_not_awaited()


def test_every_route_is_admin_only():
    """Новая ручка в этом роутере без `require_admin` не должна пройти незамеченной."""
    from app.routers.admin_app_users import router

    for route in router.routes:
        deps = {d.call for d in route.dependant.dependencies}
        assert require_admin in deps, route.path


@pytest.mark.asyncio
async def test_not_under_versioned_prefix(service):
    app.dependency_overrides[require_admin] = lambda: ADMIN
    async with await _client() as client:
        assert (await client.get("/api/v1/admin/app-users")).status_code == 404
        assert (await client.get("/api/admin/app-users")).status_code == 200


@pytest.mark.asyncio
async def test_grant_endpoint_passes_admin_and_caps_amount(service):
    app.dependency_overrides[require_admin] = lambda: ADMIN
    async with await _client() as client:
        ok = await client.post("/api/admin/app-users/437/grant", json={
            "amount": 50000, "reason": "сотрудник", "request_key": "abcDEF123_-xyz",
        })
        too_many = await client.post("/api/admin/app-users/437/grant", json={
            "amount": 2_500_001, "reason": "сотрудник", "request_key": "abcDEF123_-xyz",
        })
        no_reason = await client.post("/api/admin/app-users/437/grant", json={
            "amount": 5000, "reason": "", "request_key": "abcDEF123_-xyz",
        })
    assert ok.status_code == 200
    assert ok.json()["amount"] == 50000
    assert service.repo.grant.await_args.kwargs["admin_user_id"] == 7
    assert too_many.status_code == 422
    assert no_reason.status_code == 422


@pytest.mark.asyncio
async def test_card_rejects_unknown_period(service):
    app.dependency_overrides[require_admin] = lambda: ADMIN
    async with await _client() as client:
        assert (await client.get("/api/admin/app-users/437", params={"days": 31})).status_code == 400
        assert (await client.get("/api/admin/app-users/437", params={"days": 7})).status_code == 200
