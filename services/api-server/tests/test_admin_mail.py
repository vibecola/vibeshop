"""Почта в админке: отказы по адресам, только чтение."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.repositories.admin_mail import AdminMailRepository
from app.routers.admin_mail import get_admin_mail_service
from app.services.admin_mail import AdminMailService
from app.utils.admin_auth import require_admin
from tests.route_list import flat_routes

BOUNCED_AT = datetime(2026, 11, 8, 17, 31, tzinfo=UTC)


def _bounce_row(**overrides) -> dict:
    row = {
        "recipient": "info@lampy.ru", "status": "5.0.0", "diagnostic": "550 5.0.0 said: No such user!",
        "bounced_at": BOUNCED_AT, "bounces_count": 3, "user_id": 3, "user_type": "company",
        "company_id": 6, "company_name": "Лампы", "specialist_id": None, "specialist_name": None,
        "dismissed_at": None,
    }
    return {**row, **overrides}


@pytest.mark.asyncio
async def test_bounce_names_the_account_and_translates_the_reason():
    repo = MagicMock(list_bounces=AsyncMock(return_value=[_bounce_row()]))
    [bounce] = await AdminMailService(repo).bounces(30, None)
    assert bounce.address == "info@lampy.ru"
    assert bounce.account.name == "Лампы" and not bounce.account.dismissed
    assert bounce.reason == "такого почтового ящика нет"


@pytest.mark.asyncio
async def test_address_nobody_owns_has_no_account():
    repo = MagicMock(list_bounces=AsyncMock(return_value=[_bounce_row(
        user_id=None, user_type=None, company_id=None, company_name=None,
    )]))
    [bounce] = await AdminMailService(repo).bounces(30, None)
    assert bounce.account is None


@pytest.mark.asyncio
async def test_dismissal_counts_only_after_the_last_bounce():
    earlier = datetime(2026, 11, 1, tzinfo=UTC)
    later = datetime(2026, 11, 10, tzinfo=UTC)
    repo = MagicMock(list_bounces=AsyncMock(return_value=[
        _bounce_row(dismissed_at=earlier), _bounce_row(recipient="b@x.ru", dismissed_at=later),
    ]))
    first, second = await AdminMailService(repo).bounces(30, None)
    assert not first.account.dismissed and second.account.dismissed


@pytest.mark.asyncio
async def test_bounce_search_escapes_like_and_keeps_period():
    pool = MagicMock(fetch=AsyncMock(return_value=[]))
    await AdminMailRepository(pool).list_bounces(7, "50%_off")
    sql, days, pattern = pool.fetch.await_args.args
    assert days == 7 and pattern == "%50\\%\\_off%"
    assert "b.permanent" in sql and "u.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_unknown_period_is_422_before_the_database():
    service = MagicMock(bounces=AsyncMock())
    app.dependency_overrides[get_admin_mail_service] = lambda: service
    app.dependency_overrides[require_admin] = lambda: {"id": 1, "user_type": "admin"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/admin/mail/bounces", params={"days": 14})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 422
    service.bounces.assert_not_awaited()


@pytest.mark.asyncio
async def test_period_from_query_string_is_accepted():
    """Число из строки запроса приходит строкой: «30» должно пройти, а не дать 422."""
    service = MagicMock(bounces=AsyncMock(return_value=[]))
    app.dependency_overrides[get_admin_mail_service] = lambda: service
    app.dependency_overrides[require_admin] = lambda: {"id": 1, "user_type": "admin"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/admin/mail/bounces", params={"days": "30"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert service.bounces.await_args.args[0] == 30


@pytest.mark.asyncio
async def test_the_section_is_admin_only():
    service = MagicMock(bounces=AsyncMock())
    app.dependency_overrides[get_admin_mail_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/admin/mail/bounces")
    finally:
        app.dependency_overrides.pop(get_admin_mail_service, None)
    assert response.status_code in (401, 403)
    service.bounces.assert_not_awaited()


def test_the_section_does_not_write():
    routes = [r for r in flat_routes(app.routes) if r.path.startswith("/api/admin/mail")]
    assert routes, "раздел не найден: проверять было нечего"
    assert {m for r in routes for m in r.methods} <= {"GET", "HEAD"}
