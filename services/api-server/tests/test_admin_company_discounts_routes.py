"""Админ ставит и снимает промокод «БЛАГО» за компанию."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.models.company_discounts import (
    CompanyDiscountHistoryResponse,
    CompanyDiscountResponse,
    CurrentCompanyDiscountResponse,
)
from app.routers.admin_company_discounts import get_admin_company_discount_service
from app.services import company_discounts as module
from app.services.company_discounts import CompanyDiscountService
from app.utils import security

ADMIN = {"id": 1, "user_type": "admin"}
COMPANY_USER = {"id": 42, "user_type": "company"}
DISCOUNT = CompanyDiscountResponse(
    id=2, percent=10, scope="all", created_at=datetime(2026, 10, 9, 12, 0, tzinfo=UTC),
)
CURRENT = CurrentCompanyDiscountResponse(discount=DISCOUNT, products_affected=12)


@pytest.fixture
def service():
    service = MagicMock()
    service.require_company = AsyncMock()
    service.get_current_for = AsyncMock(return_value=CURRENT)
    service.set_for = AsyncMock(return_value=CURRENT)
    service.cancel_for = AsyncMock()
    service.history_for = AsyncMock(return_value=CompanyDiscountHistoryResponse(items=[DISCOUNT], total=1))
    return service


def _client(service, user):
    app.dependency_overrides[get_admin_company_discount_service] = lambda: service
    app.dependency_overrides[security.get_current_user_optional] = lambda: user
    return TestClient(app)


@pytest.fixture
def cleanup():
    yield
    app.dependency_overrides.pop(get_admin_company_discount_service, None)
    app.dependency_overrides.pop(security.get_current_user_optional, None)


def test_admin_reads_any_company(service, cleanup):
    with _client(service, ADMIN) as client:
        response = client.get("/api/admin/companies/77/discount")

    assert response.status_code == 200
    assert response.json()["products_affected"] == 12
    service.require_company.assert_awaited_once_with(77)
    service.get_current_for.assert_awaited_once_with(77)


def test_admin_put_passes_company_and_actor(service, cleanup):
    with _client(service, ADMIN) as client:
        response = client.put(
            "/api/admin/companies/77/discount",
            json={"percent": 15, "scope": "selected", "category_ids": [3]},
        )

    assert response.status_code == 200
    company_id, body = service.set_for.await_args.args
    assert company_id == 77
    assert (body.percent, body.scope, body.category_ids) == (15, "selected", [3])
    assert service.set_for.await_args.kwargs == {"actor_user_id": 1}


def test_admin_delete_and_history(service, cleanup):
    with _client(service, ADMIN) as client:
        assert client.delete("/api/admin/companies/77/discount").status_code == 204
        history = client.get("/api/admin/companies/77/discounts?limit=5&offset=10")

    service.cancel_for.assert_awaited_once_with(77)
    assert history.status_code == 200
    service.history_for.assert_awaited_once_with(77, 5, 10)


def test_unknown_company_is_404(service, cleanup):
    service.require_company.side_effect = HTTPException(status_code=404, detail="Компания не найдена")
    with _client(service, ADMIN) as client:
        response = client.put("/api/admin/companies/404/discount", json={"percent": 10, "scope": "all"})

    assert response.status_code == 404
    service.set_for.assert_not_awaited()


@pytest.mark.parametrize(
    ("user", "status"),
    [(None, 401), (COMPANY_USER, 403)],
)
def test_admin_routes_require_admin(service, cleanup, user, status):
    with _client(service, user) as client:
        assert client.get("/api/admin/companies/77/discount").status_code == status
        assert client.put(
            "/api/admin/companies/77/discount", json={"percent": 10, "scope": "all"}
        ).status_code == status
        assert client.delete("/api/admin/companies/77/discount").status_code == status
        assert client.get("/api/admin/companies/77/discounts").status_code == status
    service.set_for.assert_not_awaited()
    service.cancel_for.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_put_writes_owner_company_in_journal(monkeypatch):
    # Актор журнала — админ (из request_context), владелец события — компания.
    repo = MagicMock()
    repo.replace = AsyncMock(return_value=(None, {
        "id": 5, "company_id": 77, "percent": 10, "scope": "all", "exclude_on_sale": False,
        "ends_at": None, "created_at": datetime(2026, 10, 18, tzinfo=UTC),
        "created_by_user_id": 1, "ended_at": None, "end_reason": None,
    }))
    repo.count_affected = AsyncMock(return_value=0)
    repo.get_selection = AsyncMock(return_value=([], []))
    repo.list_category_options = AsyncMock(return_value=[])
    record = AsyncMock()
    monkeypatch.setattr(module, "record_user_activity", record)
    service = CompanyDiscountService(MagicMock(), repo, MagicMock())

    with _client(service, ADMIN) as client:
        try:
            repo.company_exists = AsyncMock(return_value=True)
            response = client.put("/api/admin/companies/77/discount", json={"percent": 10, "scope": "all"})
        finally:
            app.dependency_overrides.pop(get_admin_company_discount_service, None)
            app.dependency_overrides.pop(security.get_current_user_optional, None)

    assert response.status_code == 200
    assert repo.replace.await_args.args[0] == 77
    assert repo.replace.await_args.args[4] == 1
    kwargs = record.await_args.kwargs
    assert kwargs["company_id"] == 77
    assert "actor_user_id" not in kwargs


def test_routes_live_under_the_pinned_version_too(service, cleanup):
    with _client(service, ADMIN) as client:
        assert client.get("/api/v1/admin/companies/77/discount").status_code == 200
