"""Выгрузка каталога компании в официальный шаблон.

- GET /api/import/companies/export — права, область выгрузки, проксирование файла
- GET /api/import/companies/export/categories — из чего выбирать
- POST /internal/import/products/export — страницы товаров для импортёра
- CatalogExportService — пути категорий, total на первой странице, курсор
"""

import os
import sys
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


async def mock_connect_db():
    return mock_pool


with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.models.catalog_export import ExportPageRequest
    from app.routers.imports import get_catalog_export_service, get_company_service
    from app.services.catalog_export import CatalogExportService
    from app.utils.admin_auth import require_admin
    from app.utils.security import get_current_user

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

CATEGORIES = [
    {"id": 1, "name": "Мебель", "parent_id": None, "is_verified": True},
    {"id": 2, "name": "Диваны", "parent_id": 1, "is_verified": True},
    {"id": 3, "name": "Новинки", "parent_id": None, "is_verified": False},
]


def _service(rows=(), counts=None, total=0):
    repo = MagicMock()
    repo.page = AsyncMock(return_value=list(rows))
    repo.count = AsyncMock(return_value=total)
    repo.category_counts = AsyncMock(return_value=counts or {})
    category_repo = MagicMock()
    category_repo.get_all = AsyncMock(return_value=CATEGORIES)
    return CatalogExportService(repo, category_repo), repo, category_repo


def _row(product_id, category_id=2):
    return {
        "id": product_id, "sku": f"S-{product_id}", "name": "Диван", "price": Decimal("10"),
        "old_price": None, "quantity": None, "unit": "шт", "brand": None,
        "is_custom": False, "is_published": True, "about_product": None,
        "equipment": None, "warranty": None, "extra_info": None, "description": None,
        "group_id": 100 + product_id, "import_group_key": f"S-{product_id}", "group_size": 1,
        "category_id": category_id, "category_source": "manual",
        "source_category_norm": None, "images": ["https://s3/x.jpg"],
        "attributes": [{"name": "Цвет", "value": "Серый", "axis": False}],
    }


# ── сервис ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_first_page_carries_total_and_paths():
    service, repo, category_repo = _service(rows=[_row(1), _row(2, category_id=None)], total=7)

    page = await service.page(ExportPageRequest(company_id=5, limit=2))

    repo.page.assert_awaited_once_with(5, None, True, 0, 2)
    assert page.total == 7
    # Страница полная — дальше читать с последнего id.
    assert page.next_after_id == 2
    assert page.categories == {2: "Мебель / Диваны"}
    # Путь нужен и для категории на модерации.
    category_repo.get_all.assert_awaited_with(verified_only=False)


@pytest.mark.asyncio
async def test_next_page_skips_count_and_ends_on_short_page():
    service, repo, _ = _service(rows=[_row(9)])

    page = await service.page(
        ExportPageRequest(company_id=5, category_ids=[1], include_uncategorized=False,
                          after_id=8, limit=2)
    )

    repo.page.assert_awaited_once_with(5, [1], False, 8, 2)
    repo.count.assert_not_awaited()
    assert page.total is None
    assert page.next_after_id is None


@pytest.mark.asyncio
async def test_check_scope_rejects_unknown_categories():
    service, _, _ = _service()

    with pytest.raises(HTTPException) as exc:
        await service.check_scope([2, 404, 405])

    assert exc.value.status_code == 400
    assert "404, 405" in exc.value.detail


@pytest.mark.asyncio
async def test_overview_lists_company_categories():
    service, _, _ = _service(counts={2: (5, 2), 3: (1, 0), None: (4, 1)})

    overview = await service.overview(5)

    assert overview.total == 10
    assert overview.uncategorized == 4
    assert overview.without_sku == 3
    assert overview.uncategorized_without_sku == 1
    assert [
        (c.id, c.path, c.products, c.without_sku, c.is_verified) for c in overview.categories
    ] == [
        (2, "Мебель / Диваны", 5, 2, True),
        (3, "Новинки", 1, 0, False),
    ]


# ── ручки ───────────────────────────────────────────────────────────────────


@pytest.fixture
def client():
    service, repo, _ = _service(counts={2: (3, 0)})
    company_service = MagicMock()
    company_service.get_company_id_by_user_id = AsyncMock(return_value=7)
    app.dependency_overrides[get_db_pool] = lambda request=None: mock_pool
    app.dependency_overrides[get_company_service] = lambda: company_service
    app.dependency_overrides[get_catalog_export_service] = lambda: service

    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            c.export_repo = repo
            yield c

    app.dependency_overrides.clear()


def _syncdb(resp):
    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    return mock_client


def _file_response():
    resp = MagicMock()
    resp.status_code = 200
    resp.content = b"PK-xlsx"
    resp.headers = {
        "content-disposition": 'attachment; filename="catalog-7-2026-09-17.xlsx"',
        "x-export-products": "3",
        "x-export-skipped": "0",
        "content-length": "7",
    }
    return resp


@patch("app.routers.imports.httpx.AsyncClient")
def test_company_export_proxies_file(mock_httpx, client):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": 10, "user_type": "company", "company_id": 7,
    }
    mock_client = _syncdb(_file_response())
    mock_httpx.return_value = mock_client

    response = client.get("/api/import/companies/export", params={"category_id": [2, 2]})

    assert response.status_code == 200
    assert response.content == b"PK-xlsx"
    assert response.headers["content-type"] == XLSX
    assert response.headers["x-export-products"] == "3"
    assert "catalog-7" in response.headers["content-disposition"]
    url = mock_client.post.call_args.args[0]
    assert url.endswith("/import/companies/7/export")
    # С категориями товары без категории не берутся, пока их не попросили.
    assert mock_client.post.call_args.kwargs["json"] == {
        "category_ids": [2], "include_uncategorized": False,
    }


@patch("app.routers.imports.httpx.AsyncClient")
def test_company_export_without_categories_takes_everything(mock_httpx, client):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": 10, "user_type": "company", "company_id": 7,
    }
    mock_client = _syncdb(_file_response())
    mock_httpx.return_value = mock_client

    response = client.get("/api/import/companies/export")

    assert response.status_code == 200
    assert mock_client.post.call_args.kwargs["json"] == {
        "category_ids": None, "include_uncategorized": True,
    }


@patch("app.routers.imports.httpx.AsyncClient")
def test_export_only_uncategorized(mock_httpx, client):
    """`category_id=0` — ни одной категории: без него пустой список значил бы «все»."""
    app.dependency_overrides[get_current_user] = lambda: {
        "id": 10, "user_type": "company", "company_id": 7,
    }
    mock_client = _syncdb(_file_response())
    mock_httpx.return_value = mock_client

    response = client.get(
        "/api/import/companies/export", params={"category_id": 0, "uncategorized": "true"}
    )

    assert response.status_code == 200
    assert mock_client.post.call_args.kwargs["json"] == {
        "category_ids": [], "include_uncategorized": True,
    }


@patch("app.routers.imports.httpx.AsyncClient")
def test_export_passes_too_large_through(mock_httpx, client):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": 10, "user_type": "company", "company_id": 7,
    }
    resp = MagicMock()
    resp.status_code = 413
    resp.json.return_value = {"detail": "Выберите меньше категорий."}
    mock_httpx.return_value = _syncdb(resp)

    response = client.get("/api/import/companies/export")

    assert response.status_code == 413
    assert response.json()["detail"] == "Выберите меньше категорий."


@patch("app.routers.imports.httpx.AsyncClient")
def test_export_rejects_unknown_category_before_importer(mock_httpx, client):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": 10, "user_type": "company", "company_id": 7,
    }
    mock_client = _syncdb(_file_response())
    mock_httpx.return_value = mock_client

    response = client.get("/api/import/companies/export", params={"category_id": 999})

    assert response.status_code == 400
    mock_client.post.assert_not_called()


def test_export_forbidden_for_specialist(client):
    app.dependency_overrides[get_current_user] = lambda: {"id": 30, "user_type": "specialist"}

    assert client.get("/api/import/companies/export").status_code == 403
    assert client.get("/api/import/companies/export/categories").status_code == 403


def test_company_export_categories(client):
    app.dependency_overrides[get_current_user] = lambda: {
        "id": 10, "user_type": "company", "company_id": 7,
    }

    response = client.get("/api/import/companies/export/categories")

    assert response.status_code == 200
    assert response.json()["categories"][0]["path"] == "Мебель / Диваны"
    client.export_repo.category_counts.assert_awaited_once_with(7)


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_export_uses_path_company(mock_httpx, client):
    app.dependency_overrides[require_admin] = lambda: {"id": 1, "user_type": "admin"}
    mock_client = _syncdb(_file_response())
    mock_httpx.return_value = mock_client

    response = client.get(
        "/api/import/admin/companies/42/export",
        params={"category_id": 1, "uncategorized": "true"},
    )

    assert response.status_code == 200
    assert mock_client.post.call_args.args[0].endswith("/import/companies/42/export")
    assert mock_client.post.call_args.kwargs["json"] == {
        "category_ids": [1], "include_uncategorized": True,
    }


def test_internal_export_requires_token(client):
    response = client.post("/internal/import/products/export", json={"company_id": 7})
    assert response.status_code == 403


def test_internal_export_returns_page(client):
    token = os.environ.get("ADMIN_TOKEN", "")
    service, repo, _ = _service(rows=[_row(1)], total=1)
    with patch("app.routers.internal.CatalogExportService", return_value=service):
        response = client.post(
            "/internal/import/products/export",
            json={"company_id": 7, "limit": 10},
            headers={"X-Admin-Token": token},
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1
    assert body["next_after_id"] is None
    assert body["products"][0]["attributes"] == [
        {"name": "Цвет", "value": "Серый", "axis": False},
    ]
    assert body["categories"] == {"2": "Мебель / Диваны"}
