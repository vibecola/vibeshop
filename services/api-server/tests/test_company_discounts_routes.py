"""HTTP-контракт скидки компании (NEC-612)."""

from datetime import UTC, date, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.company_discounts import (
    CompanyDiscountHistoryResponse,
    CompanyDiscountResponse,
    CurrentCompanyDiscountResponse,
)
from app.routers.company_discounts import get_company_discount_service
from app.utils import security

COMPANY = {"id": 42, "user_type": "company"}
DISCOUNT = CompanyDiscountResponse(
    id=2, percent=10, scope="all",
    ends_at=datetime(2026, 10, 20, 21, 0, tzinfo=UTC), ends_on=date(2026, 10, 20),
    created_at=datetime(2026, 10, 9, 12, 0, tzinfo=UTC),
)


@pytest.fixture
def service():
    service = MagicMock()
    service.get_current = AsyncMock(
        return_value=CurrentCompanyDiscountResponse(discount=DISCOUNT, products_affected=12)
    )
    service.set = AsyncMock(
        return_value=CurrentCompanyDiscountResponse(discount=DISCOUNT, products_affected=12)
    )
    service.cancel = AsyncMock()
    service.history = AsyncMock(return_value=CompanyDiscountHistoryResponse(items=[DISCOUNT], total=1))
    return service


@pytest.fixture
def client(service):
    app.dependency_overrides[get_company_discount_service] = lambda: service
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_company_discount_service, None)
    app.dependency_overrides.pop(security.get_current_user, None)


def test_get_current(client):
    response = client.get("/api/companies/me/discount")

    assert response.status_code == 200
    body = response.json()
    assert body["discount"]["percent"] == 10
    assert body["discount"]["ends_on"] == "2026-10-20"
    assert body["products_affected"] == 12


def test_put_passes_the_body_to_the_service(client, service):
    response = client.put(
        "/api/companies/me/discount",
        json={"percent": 10, "scope": "regular", "ends_on": "2026-10-20"},
    )

    assert response.status_code == 200
    user, body = service.set.await_args.args
    assert user == COMPANY
    # Старый фронт шлёт «regular»: в сервис оно приходит уже охватом «все» без акционных.
    assert (body.percent, body.scope, body.exclude_on_sale, body.ends_on) == (10, "all", True, date(2026, 10, 20))


def test_put_passes_the_selection(client, service):
    response = client.put(
        "/api/companies/me/discount",
        json={"percent": 10, "scope": "selected", "category_ids": [3], "product_ids": [9, 10]},
    )

    assert response.status_code == 200
    _, body = service.set.await_args.args
    assert (body.scope, body.category_ids, body.product_ids) == ("selected", [3], [9, 10])


def test_company_role_still_required_on_me_routes():
    # Без сессии кабинетные ручки отвечают 401 — путь админа их не открыл.
    with TestClient(app) as test_client:
        assert test_client.get("/api/companies/me/discount").status_code == 401
        assert test_client.put("/api/companies/me/discount", json={"percent": 10, "scope": "all"}).status_code == 401


def test_delete_answers_204(client, service):
    response = client.delete("/api/companies/me/discount")

    assert response.status_code == 204
    service.cancel.assert_awaited_once_with(COMPANY)


def test_history_is_paged(client, service):
    response = client.get("/api/companies/me/discounts?limit=5&offset=10")

    assert response.status_code == 200
    assert response.json()["total"] == 1
    service.history.assert_awaited_once_with(COMPANY, 5, 10)


def test_routes_live_under_the_pinned_version_too(client):
    assert client.get("/api/v1/companies/me/discount").status_code == 200
