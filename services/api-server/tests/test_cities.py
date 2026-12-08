import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Setup paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.utils import security
from app.utils.hmac_auth import verify_hmac_signature

# --- Fixtures ---
mock_pool = MagicMock()
mock_pool.close = AsyncMock()

async def mock_connect_db():
    return mock_pool

@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    # Disable redis startup
    with patch("app.main.connect_db", mock_connect_db):
        with patch("app.main.create_redis_pool", AsyncMock()):
             with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()

async def mock_admin_user():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}

async def mock_regular_user():
    return {"id": 2, "username": "user", "user_type": UserType.SPECIALIST}

# --- Tests ---

@patch("app.services.cities.CityService.add_city", new_callable=AsyncMock)
def test_add_city_admin(mock_add, client):
    """Admin can add city"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_add.return_value = {"id": 1, "name": "Moscow"}

    response = client.post("/api/cities/", json={"name": "Moscow"})
    assert response.status_code == 201
    assert response.json()["name"] == "Moscow"

def test_add_city_forbidden(client):
    """Regular user cannot add city"""
    app.dependency_overrides[security.get_current_user] = mock_regular_user
    response = client.post("/api/cities/", json={"name": "Ekaterinburg"})
    assert response.status_code == 403

@patch("app.services.cities.CityService.remove_city", new_callable=AsyncMock)
def test_remove_city_admin(mock_remove, client):
    """Admin can remove city"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_remove.return_value = None

    response = client.delete("/api/cities/1")
    assert response.status_code == 204

def test_remove_city_forbidden(client):
    """Regular user cannot remove city"""
    app.dependency_overrides[security.get_current_user] = mock_regular_user
    response = client.delete("/api/cities/1")
    assert response.status_code == 403

@patch("app.services.cities.CityService.add_city", new_callable=AsyncMock)
def test_add_city_with_geo(mock_add, client):
    """Admin can add city with region, fias_id, center and sort_weight"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_add.return_value = {
        "id": 5, "name": "Киров", "region": "Кировская обл",
        "fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
        "lat": 58.6036, "lon": 49.668, "sort_weight": 10,
    }

    response = client.post("/api/cities/", json={
        "name": "Киров", "region": "Кировская обл",
        "fias_id": "0c5b2444-70a0-4932-980c-b4dc0d3f02b5",
        "lat": 58.6036, "lon": 49.668, "sort_weight": 10,
    })
    assert response.status_code == 201
    body = response.json()
    assert body["region"] == "Кировская обл"
    assert body["lat"] == 58.6036 and body["lon"] == 49.668
    assert body["sort_weight"] == 10
    # Сервис получил распарсенную модель с координатами
    assert mock_add.await_args.args[0].lon == 49.668


def test_add_city_lat_without_lon_rejected(client):
    """lat без lon (и наоборот) отклоняется валидацией"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    response = client.post("/api/cities/", json={"name": "Тест", "lat": 55.7})
    assert response.status_code == 422


@patch("app.routers.cities.suggest_cities", new_callable=AsyncMock)
def test_suggest_city_admin(mock_suggest, client):
    """Admin gets DaData city suggestions with auto-filled geo"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_suggest.return_value = [{
        "name": "Киров", "label": "Киров, Кировская обл", "region": "Кировская обл",
        "fias_id": "452a2ddf-88a1-4e35-8d8d-8635493768d4", "lat": 58.6034972, "lon": 49.6680445,
    }]

    response = client.post("/api/cities/suggest", json={"q": "Киро"})
    assert response.status_code == 200
    body = response.json()
    assert body[0]["region"] == "Кировская обл"
    assert body[0]["fias_id"] == "452a2ddf-88a1-4e35-8d8d-8635493768d4"
    mock_suggest.assert_awaited_once()


def test_suggest_city_forbidden(client):
    """Regular user cannot use city suggestions"""
    app.dependency_overrides[security.get_current_user] = mock_regular_user
    response = client.post("/api/cities/suggest", json={"q": "Киро"})
    assert response.status_code == 403


@patch("app.services.cities.CityService.list_cities", new_callable=AsyncMock)
def test_list_cities(mock_list, client):
    """List cities returns dictionary with current_city and list of cities"""
    mock_list.return_value = {
        "current_city": None,
        "cities": [{"id": 1, "name": "Moscow"}, {"id": 2, "name": "Spb"}]
    }
    
    response = client.get("/api/cities/")
    assert response.status_code == 200
    data = response.json()
    assert "cities" in data
    assert "current_city" in data
    assert len(data["cities"]) == 2


@patch("app.services.cities.CityService.resolve_by_location", new_callable=AsyncMock)
def test_resolve_city_found(mock_resolve, client):
    """Координаты внутри отсечки города — эндпоинт отдаёт город без логина"""
    app.dependency_overrides[verify_hmac_signature] = lambda: None
    mock_resolve.return_value = {"id": 1, "name": "Ростов-на-Дону", "sort_weight": 0}

    response = client.post("/api/cities/resolve", json={"lat": 47.2357, "lon": 39.7015})
    assert response.status_code == 200
    assert response.json()["id"] == 1
    mock_resolve.assert_awaited_once_with(47.2357, 39.7015)


@patch("app.services.cities.CityService.resolve_by_location", new_callable=AsyncMock)
def test_resolve_city_not_found(mock_resolve, client):
    """Координаты вне отсечки любого города — null, а не ошибка"""
    app.dependency_overrides[verify_hmac_signature] = lambda: None
    mock_resolve.return_value = None

    response = client.post("/api/cities/resolve", json={"lat": 0.0, "lon": 0.0})
    assert response.status_code == 200
    assert response.json() is None


def test_resolve_city_requires_hmac(client):
    """Без X-Timestamp/X-Signature запрос отклоняется (публичный, но подписанный эндпоинт)"""
    response = client.post("/api/cities/resolve", json={"lat": 47.2357, "lon": 39.7015})
    assert response.status_code == 401
