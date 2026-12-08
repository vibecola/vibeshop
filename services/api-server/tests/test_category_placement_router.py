"""Ручки раскладки товаров папки (routers/imports.py)."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis
from app.routers.imports import get_category_placement_service, get_company_service
from app.utils.security import get_current_user, get_current_user_optional

placement = MagicMock()
company_service = MagicMock()
company_service.get_company_id_by_user_id = AsyncMock(return_value=41)

MAPPINGS = {"company_id": 41, "mappings": [
    {"source_path_raw": "Декор", "source_path_norm": "декор", "target_category_id": 8},
]}


@pytest.fixture
def client():
    placement.reset_mock()
    app.dependency_overrides[get_db_pool] = lambda request=None: MagicMock()
    app.dependency_overrides[get_company_service] = lambda: company_service
    app.dependency_overrides[get_category_placement_service] = lambda: placement
    redis = MagicMock()
    redis.get = AsyncMock(return_value=None)
    app.dependency_overrides[get_redis] = lambda request=None: redis
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _company():
    return {"id": 10, "user_type": "company", "company_id": 41}


def _admin():
    return {"id": 99, "user_type": "admin"}


def _specialist():
    return {"id": 30, "user_type": "specialist"}


def _importer(body=MAPPINGS, status_code=200):
    resp = MagicMock(status_code=status_code)
    resp.json.return_value = body
    client = MagicMock()
    client.get = AsyncMock(return_value=resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    return client


@patch("app.routers.imports.httpx.AsyncClient")
def test_overview_uses_session_company_and_folder_target(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _company
    importer = _importer()
    mock_httpx.return_value = importer
    placement.overview = AsyncMock(return_value={"totals": {}})

    r = client.get("/api/import/companies/category-mappings/placement", params={"folder": "декор"})

    assert r.status_code == 200
    assert importer.get.call_args[0][0].endswith("/import/companies/41/category-mappings")
    placement.overview.assert_awaited_once_with(41, "декор", "Декор", 8, None)


@patch("app.routers.imports.httpx.AsyncClient")
def test_overview_passes_unsaved_section(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _company
    mock_httpx.return_value = _importer()
    placement.overview = AsyncMock(return_value={})

    client.get("/api/import/companies/category-mappings/placement", params={"folder": "декор", "section_id": 8})

    placement.overview.assert_awaited_once_with(41, "декор", "Декор", 8, 8)


@patch("app.routers.imports.httpx.AsyncClient")
def test_overview_of_unknown_folder_is_404(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _company
    mock_httpx.return_value = _importer()
    placement.overview = AsyncMock()

    r = client.get("/api/import/companies/category-mappings/placement", params={"folder": "нет такой"})

    assert r.status_code == 404
    placement.overview.assert_not_awaited()


def test_specialist_cannot_see_placement(client):
    app.dependency_overrides[get_current_user] = _specialist
    r = client.get("/api/import/companies/category-mappings/placement", params={"folder": "декор"})
    assert r.status_code == 403


def test_place_on_shelf(client):
    app.dependency_overrides[get_current_user] = _company
    placement.place = AsyncMock(return_value={"moved": 2, "category": {"id": 67, "path": "Декор / Вазы"}})

    r = client.post("/api/import/companies/category-mappings/placement",
                    json={"group_ids": [1, 2], "category_id": 67})

    assert r.status_code == 200
    assert r.json()["moved"] == 2
    placement.place.assert_awaited_once_with(41, [1, 2], 67)


@pytest.mark.parametrize("body", [
    {"group_ids": [1], "category_id": 67, "follow_folder": True},
    {"group_ids": [1]},
    {"group_ids": [], "category_id": 67},
])
def test_place_needs_exactly_one_action_and_some_groups(client, body):
    app.dependency_overrides[get_current_user] = _company
    placement.place = AsyncMock()
    r = client.post("/api/import/companies/category-mappings/placement", json=body)
    assert r.status_code == 422
    placement.place.assert_not_awaited()


@patch("app.routers.imports.httpx.AsyncClient")
def test_follow_folder_uses_importer_targets(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _company
    mock_httpx.return_value = _importer()
    placement.follow_folder = AsyncMock(return_value={"moved": 1, "category": None})

    r = client.post("/api/import/companies/category-mappings/placement",
                    json={"group_ids": [1], "follow_folder": True})

    assert r.status_code == 200
    placement.follow_folder.assert_awaited_once_with(41, [1], {"декор": 8})


def test_summary_for_company(client):
    app.dependency_overrides[get_current_user] = _company
    placement.summary = AsyncMock(return_value=[])
    r = client.get("/api/import/companies/category-mappings/placement-summary")
    assert r.status_code == 200
    placement.summary.assert_awaited_once_with(41)


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_overview_uses_company_from_path(mock_httpx, client):
    app.dependency_overrides[get_current_user_optional] = _admin
    importer = _importer({"company_id": 7, "mappings": MAPPINGS["mappings"]})
    mock_httpx.return_value = importer
    placement.overview = AsyncMock(return_value={})

    r = client.get("/api/import/admin/companies/7/category-mappings/placement", params={"folder": "декор"})

    assert r.status_code == 200
    assert importer.get.call_args[0][0].endswith("/import/companies/7/category-mappings")
    placement.overview.assert_awaited_once_with(7, "декор", "Декор", 8, None)


def test_admin_place_and_summary_use_company_from_path(client):
    app.dependency_overrides[get_current_user_optional] = _admin
    placement.place = AsyncMock(return_value={"moved": 1, "category": {"id": 67, "path": "x"}})
    placement.summary = AsyncMock(return_value=[])

    client.post("/api/import/admin/companies/7/category-mappings/placement",
                json={"group_ids": [1], "category_id": 67})
    client.get("/api/import/admin/companies/7/category-mappings/placement-summary")

    placement.place.assert_awaited_once_with(7, [1], 67)
    placement.summary.assert_awaited_once_with(7)


def test_company_cannot_use_admin_placement(client):
    app.dependency_overrides[get_current_user_optional] = _company
    r = client.get("/api/import/admin/companies/7/category-mappings/placement-summary")
    assert r.status_code == 403
