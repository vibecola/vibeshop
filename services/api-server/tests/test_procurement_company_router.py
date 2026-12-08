"""Роутер компании комплектации (NEC-617): монтирование и тонкая обвязка над сервисом."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.procurement import (
    CompanyOfferResponse,
    CompanyRequestListResponse,
    CompanyTabCounts,
    NewCountResponse,
)
from app.routers.procurement_company import get_company_service
from app.utils import security
from app.utils.rate_limit import limiter
from tests.route_list import flat_routes

COMPANY_USER = {"id": 20, "user_type": "company", "company_id": 5}


@pytest.fixture
def service_mock():
    return MagicMock(
        list_requests=AsyncMock(return_value=CompanyRequestListResponse(items=[], total=0, offset=0, limit=20)),
        new_count=AsyncMock(return_value=NewCountResponse(count=4)),
        tab_counts=AsyncMock(return_value=CompanyTabCounts(new=3, mine=2, won=1, closed=0)),
        get_request=AsyncMock(),
        put_offer=AsyncMock(),
        withdraw_offer=AsyncMock(return_value=None),
        my_categories=AsyncMock(return_value=[]),
    )


@pytest.fixture
def client(service_mock):
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY_USER
    app.dependency_overrides[get_company_service] = lambda: service_mock
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_routes_are_mounted_under_api_only_and_not_v1():
    paths = {r.path for r in flat_routes(app.routes)}
    assert "/api/procurement/company/requests" in paths
    assert "/api/v1/procurement/company/requests" not in paths


def test_list_passes_defaults(client, service_mock):
    assert client.get("/api/procurement/company/requests").status_code == 200
    service_mock.list_requests.assert_awaited_once_with(COMPANY_USER, "new", None, "new", 0, 20)


def test_bad_tab_is_422(client):
    assert client.get("/api/procurement/company/requests?tab=foo").status_code == 422


def test_new_count_is_not_parsed_as_id(client, service_mock):
    resp = client.get("/api/procurement/company/requests/new-count")
    assert resp.status_code == 200 and resp.json() == {"count": 4}
    service_mock.get_request.assert_not_awaited()


def test_tab_counts_is_not_parsed_as_id(client, service_mock):
    resp = client.get("/api/procurement/company/requests/tab-counts")
    assert resp.status_code == 200 and resp.json() == {"new": 3, "mine": 2, "won": 1, "closed": 0}
    service_mock.tab_counts.assert_awaited_once_with(COMPANY_USER)
    service_mock.get_request.assert_not_awaited()


def test_list_passes_tab_search_sort_and_paging(client, service_mock):
    url = "/api/procurement/company/requests?tab=mine&q=люстра&sort=budget&offset=20&limit=10"
    assert client.get(url).status_code == 200
    service_mock.list_requests.assert_awaited_once_with(COMPANY_USER, "mine", "люстра", "budget", 20, 10)


def test_category_filter_is_gone(client, service_mock):
    """Проект отвечает на несколько категорий сразу: фильтра и счётчиков по категории больше нет (NEC-640)."""
    paths = {r.path for r in flat_routes(app.routes)}
    assert "/api/procurement/company/requests/categories" not in paths
    assert client.get("/api/procurement/company/requests/categories").status_code == 422  # читается как id
    assert client.get("/api/procurement/company/requests?category_id=7").status_code == 200
    service_mock.list_requests.assert_awaited_once_with(COMPANY_USER, "new", None, "new", 0, 20)


def test_put_offer_without_items_is_422(client):
    body = {"manager_name": "Иван", "manager_phone": "+7"}
    assert client.put("/api/procurement/company/requests/7/offer", json=body).status_code == 422


def test_delete_offer_returns_204(client, service_mock):
    resp = client.delete("/api/procurement/company/requests/7/offer")
    assert resp.status_code == 204 and resp.content == b""
    service_mock.withdraw_offer.assert_awaited_once_with(COMPANY_USER, 7)


def test_categories_mine(client):
    assert client.get("/api/procurement/company/categories/mine").json() == []


@pytest.mark.parametrize(
    "url",
    [
        "/api/procurement/company/requests/99999999999999999999",
        "/api/procurement/company/requests/0",
        "/api/procurement/company/requests?offset=99999999999999999999",
    ],
)
def test_ids_out_of_int4_are_422(client, url):
    assert client.get(url).status_code == 422


def test_withdraw_is_rate_limited(client):
    limiter.reset()  # счётчик у PUT и DELETE одного адреса общий
    codes = [client.delete("/api/procurement/company/requests/7/offer").status_code for _ in range(31)]
    assert codes[0] == 204 and codes[-1] == 429


def test_put_offer_is_rate_limited(client, service_mock):
    limiter.reset()
    now = datetime(2026, 10, 1, tzinfo=UTC)
    service_mock.put_offer.return_value = CompanyOfferResponse(
        id=9, status="sent", items=[], manager_name="Иван", manager_phone="+7", created_at=now, updated_at=now
    )
    body = {"items": [{"product_id": 1}], "manager_name": "Иван", "manager_phone": "+7"}
    codes = [client.put("/api/procurement/company/requests/7/offer", json=body).status_code for _ in range(31)]
    assert codes[0] == 200 and codes[-1] == 429
    assert service_mock.put_offer.await_count == 30


def test_card_passes_link_source(client, service_mock):
    from fastapi import HTTPException

    service_mock.get_request.side_effect = HTTPException(404)
    client.get("/api/procurement/company/requests/7?from=email")
    service_mock.get_request.assert_awaited_with(COMPANY_USER, 7, "email")
    client.get("/api/procurement/company/requests/7")
    service_mock.get_request.assert_awaited_with(COMPANY_USER, 7, "cabinet")


def test_card_rejects_unknown_source(client, service_mock):
    assert client.get("/api/procurement/company/requests/7?from=sms").status_code == 422
    service_mock.get_request.assert_not_awaited()


def test_card_with_contact_is_not_cached(client, service_mock):
    service_mock.get_request.return_value = {
        "id": 7,
        "title": "Люстра",
        "text": "Люстра над столом",
        "status": "open",
        "created_at": datetime(2026, 10, 1, tzinfo=UTC),
        "files_count": 0,
        "contact": {"mode": "designer", "phone": "+7 900 000-00-01"},
        "specialist": {"id": 9, "full_name": "Дизайнер"},
        "reward_allowed": False,
    }
    response = client.get("/api/procurement/company/requests/7")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
