"""Сводка скидок для админа: GET /admin/discounts."""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.company_discounts import CompanyDiscountSet
from app.repositories.company_discounts import CompanyDiscountRepository
from app.repositories.orders import PROMO_DISCOUNT_SQL
from app.routers.admin_company_discounts import get_admin_company_discount_service
from app.services.company_discounts import CompanyDiscountService
from app.utils import security

ADMIN = {"id": 1, "user_type": "admin"}
COMPANY_USER = {"id": 42, "user_type": "company"}


def _row(**over):
    row = {
        "id": 5, "company_id": 7, "company_name": "Ромашка", "percent": 10, "scope": "all",
        "exclude_on_sale": False, "ends_at": None, "created_at": datetime(2026, 10, 1, tzinfo=UTC),
        "created_by_user_id": 1, "created_by_is_admin": True, "ended_at": None, "end_reason": None,
        "categories_count": 2, "products_count": 0, "orders_30d": 3, "promo_discount_30d": Decimal("150.50"),
        "total_count": 1,
    }
    row.update(over)
    return row


def _repo(rows=None):
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=rows if rows is not None else [_row()])
    return CompanyDiscountRepository(pool), pool


@pytest.mark.asyncio
async def test_summary_active_only_by_default():
    repo, pool = _repo()
    await repo.summary("active", None, 50, 0)
    sql = pool.fetch.await_args.args[0]
    assert "ended_at IS NULL" in sql and "ends_at > now()" in sql


@pytest.mark.asyncio
async def test_summary_all_has_no_active_filter():
    repo, pool = _repo()
    await repo.summary("all", None, 50, 0)
    assert "ends_at > now()" not in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_summary_counts_promo_orders_excluding_load_test():
    repo, pool = _repo()
    await repo.summary("active", None, 50, 0)
    sql = pool.fetch.await_args.args[0]
    assert "promo_code IS NOT NULL" in sql
    # Заказ с кодом, где ни одна строка компании не подешевела, не считается.
    assert f"AND {PROMO_DISCOUNT_SQL} IS NOT NULL" in sql
    assert "is_load_test" in sql
    assert "deleted_at IS NULL" in sql
    assert "price_before_promo" in sql
    assert "interval '30 days'" in sql


@pytest.mark.asyncio
async def test_summary_search_escapes_like():
    repo, pool = _repo()
    await repo.summary("all", "100%_a", 50, 0)
    args = pool.fetch.await_args.args
    assert "ILIKE" in args[0]
    assert r"%100\%\_a%" in args


@pytest.mark.asyncio
async def test_service_maps_rows():
    repo, _ = _repo([_row(), _row(id=6, created_by_is_admin=False, created_by_user_id=None)])
    service = CompanyDiscountService(MagicMock(), repo, MagicMock())
    result = await service.summary("active", None, 50, 0)
    assert result.total == 1
    first, second = result.items
    assert first.created_by_kind == "admin" and second.created_by_kind == "company"
    assert first.categories_count == 2 and first.orders_30d == 3
    assert first.promo_discount_30d == Decimal("150.50")
    assert first.discount.percent == 10 and first.company_name == "Ромашка"


@pytest.fixture
def service():
    service = MagicMock()
    service.summary = AsyncMock(return_value={"items": [], "total": 0})
    service.require_company = AsyncMock()
    return service


@pytest.fixture
def cleanup():
    yield
    app.dependency_overrides.pop(get_admin_company_discount_service, None)
    app.dependency_overrides.pop(security.get_current_user_optional, None)


def _client(service, user):
    app.dependency_overrides[get_admin_company_discount_service] = lambda: service
    app.dependency_overrides[security.get_current_user_optional] = lambda: user
    return TestClient(app)


def test_summary_route_passes_filters(service, cleanup):
    with _client(service, ADMIN) as client:
        response = client.get("/api/admin/discounts?status=all&q=ром&limit=10&offset=5")
    assert response.status_code == 200
    service.summary.assert_awaited_once_with("all", "ром", 10, 5)


def test_summary_default_is_active(service, cleanup):
    with _client(service, ADMIN) as client:
        assert client.get("/api/admin/discounts").status_code == 200
    service.summary.assert_awaited_once_with("active", None, 50, 0)


def test_summary_rejects_unknown_status(service, cleanup):
    with _client(service, ADMIN) as client:
        assert client.get("/api/admin/discounts?status=zzz").status_code == 422


@pytest.mark.parametrize(("user", "status"), [(None, 401), (COMPANY_USER, 403)])
def test_summary_requires_admin(service, cleanup, user, status):
    with _client(service, user) as client:
        assert client.get("/api/admin/discounts").status_code == status
    service.summary.assert_not_awaited()


@pytest.mark.parametrize("field", ["category_ids", "product_ids"])
def test_oversized_ids_are_422_not_500(field):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CompanyDiscountSet(percent=10, scope="selected", **{field: [2**31]})
    with pytest.raises(ValidationError):
        CompanyDiscountSet(percent=10, scope="selected", **{field: [0]})
    CompanyDiscountSet(percent=10, scope="selected", **{field: [2**31 - 1]})


def test_oversized_id_over_http_is_422(service, cleanup):
    with _client(service, ADMIN) as client:
        response = client.put(
            "/api/admin/companies/77/discount",
            json={"percent": 10, "scope": "selected", "category_ids": [2**31]},
        )
    assert response.status_code == 422
