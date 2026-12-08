import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault('JWT_SECRET_KEY', 'test_jwt_secret_key_for_testing_only_32chars')
os.environ.setdefault('ADMIN_TOKEN', 'test_admin_token_for_testing')
os.environ.setdefault('DB_PASSWORD', 'test_db_password')

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.models.attributes import AttributeUpdate


def test_attribute_update_only_is_filterable():
    """PATCH с только is_filterable=True не должен падать с ValueError."""
    model = AttributeUpdate(is_filterable=True)
    assert model.is_filterable is True


def test_attribute_update_only_is_filterable_false():
    """PATCH с is_filterable=False тоже валиден."""
    model = AttributeUpdate(is_filterable=False)
    assert model.is_filterable is False


def test_attribute_update_only_filter_type():
    """PATCH с только filter_type='range' не должен падать."""
    model = AttributeUpdate(filter_type="range")
    assert model.filter_type == "range"


def test_filter_config_response_model():
    """FilterConfigResponse содержит typesense_field, нет values."""
    from app.models.attributes import FilterConfigResponse
    data = {
        "id": 10,
        "name": "Цвет",
        "value_type": "color",
        "unit": None,
        "filter_type": "checkbox",
        "typesense_field": "attr_tsvet",
    }
    model = FilterConfigResponse(**data)
    assert model.typesense_field == "attr_tsvet"
    assert not hasattr(model, "values")


@pytest.mark.asyncio
async def test_repo_get_filter_config_returns_filterable_attrs():
    """Репозиторий возвращает только is_filterable атрибуты."""
    from app.repositories.categories import CategoryRepository

    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[
        {"id": 10, "name": "Цвет", "value_type": "color", "unit": None, "filter_type": "checkbox"},
        {"id": 15, "name": "Размер", "value_type": "number", "unit": "мм", "filter_type": "range"},
    ])

    repo = CategoryRepository(pool)
    result = await repo.get_filter_config(category_id=1)

    assert len(result) == 2
    assert result[0]["name"] == "Цвет"
    pool.fetch.assert_awaited_once()
    call_args = pool.fetch.call_args
    assert "is_filterable" in call_args[0][0]


@pytest.mark.asyncio
async def test_service_get_filter_config_adds_typesense_field():
    """Сервис добавляет typesense_field к каждому атрибуту.

    Поле — фильтровое (NEC-452), а не attr_*: «от–до» по числам fn_*, галочки
    по строкам f_*, в том числе у числовой характеристики с галочками.
    """
    from app.repositories.categories import CategoryRepository
    from app.services.categories import CategoryService

    repo = MagicMock(spec=CategoryRepository)
    repo.get_by_id = AsyncMock(return_value={"id": 1, "name": "Плитка"})
    repo.get_filter_config = AsyncMock(return_value=[
        {"id": 10, "name": "Цвет", "value_type": "color", "unit": None, "filter_type": "checkbox"},
        {"id": 15, "name": "Размер", "value_type": "number", "unit": "мм", "filter_type": "range"},
        {"id": 16, "name": "Толщина", "value_type": "number", "unit": "мм", "filter_type": "checkbox"},
    ])

    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.pipeline = AsyncMock()

    service = CategoryService(repo, redis)
    result = await service.get_filter_config(category_id=1)

    assert len(result) == 3
    assert result[0]["typesense_field"] == "f_tsvet"
    assert result[1]["typesense_field"] == "fn_razmer"
    assert result[2]["typesense_field"] == "f_tolshchina"


@pytest.mark.asyncio
async def test_service_get_filter_config_404():
    """Сервис бросает 404 если категория не найдена."""
    from fastapi import HTTPException
    from app.repositories.categories import CategoryRepository
    from app.services.categories import CategoryService

    repo = MagicMock(spec=CategoryRepository)
    repo.get_by_id = AsyncMock(return_value=None)

    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)

    service = CategoryService(repo, redis)

    with pytest.raises(HTTPException) as exc_info:
        await service.get_filter_config(category_id=999)
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_service_get_filter_config_cache_hit():
    """Сервис возвращает данные из кеша без обращения к БД."""
    import json
    from app.repositories.categories import CategoryRepository
    from app.services.categories import CategoryService

    cached = [
        {"id": 10, "name": "Цвет", "value_type": "color", "unit": None,
         "filter_type": "checkbox", "typesense_field": "attr_tsvet"},
    ]

    repo = MagicMock(spec=CategoryRepository)
    repo.get_by_id = AsyncMock(return_value={"id": 1, "name": "Плитка"})

    redis = AsyncMock()
    redis.get = AsyncMock(return_value=json.dumps(cached, ensure_ascii=False))

    service = CategoryService(repo, redis)
    result = await service.get_filter_config(category_id=1)

    assert result[0]["typesense_field"] == "attr_tsvet"
    repo.get_filter_config.assert_not_awaited()


from fastapi.testclient import TestClient
from unittest.mock import patch

_mock_pool = MagicMock()
_mock_redis = AsyncMock()
_mock_redis.get = AsyncMock(return_value=None)
_mock_redis.set = AsyncMock()
_mock_redis.delete = AsyncMock()
_mock_redis.smembers = AsyncMock(return_value=set())
_mock_redis.pipeline = AsyncMock()


@pytest.fixture
def client():
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    app.dependency_overrides[get_db_pool] = lambda: _mock_pool
    app.dependency_overrides[get_redis] = lambda: _mock_redis
    with patch("app.main.connect_db", AsyncMock()):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=_mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


@patch("app.services.categories.CategoryService.get_filter_config", new_callable=AsyncMock)
def test_get_category_filters_endpoint_returns_config(mock_get, client):
    """GET /api/categories/{id}/filters возвращает конфиг без values."""
    mock_get.return_value = [
        {"id": 10, "name": "Цвет", "value_type": "color", "unit": None,
         "filter_type": "checkbox", "typesense_field": "attr_tsvet"},
        {"id": 15, "name": "Размер", "value_type": "number", "unit": "мм",
         "filter_type": "range", "typesense_field": "attr_razmer"},
    ]

    response = client.get("/api/categories/1/filters")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["typesense_field"] == "attr_tsvet"
    assert data[1]["filter_type"] == "range"
    assert data[1]["unit"] == "мм"
    assert "values" not in data[0]
    mock_get.assert_awaited_once_with(1)


@patch("app.services.categories.CategoryService.get_filter_config", new_callable=AsyncMock)
def test_get_category_filters_endpoint_404(mock_get, client):
    """GET /api/categories/{id}/filters возвращает 404 для несуществующей категории."""
    from fastapi import HTTPException
    mock_get.side_effect = HTTPException(status_code=404, detail="Категория не найдена")

    response = client.get("/api/categories/999/filters")
    assert response.status_code == 404
    assert response.json()["detail"] == "Категория не найдена"
