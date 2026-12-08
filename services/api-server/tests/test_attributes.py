import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ['JWT_SECRET_KEY'] = 'test_key'
os.environ['ADMIN_TOKEN'] = 'test_token'

from app.database import get_db_pool
from app.main import app
from app.models import AttributeType, AttributeUpdate, UserType
from app.redis import get_redis
from app.repositories.attributes import AttributeRepository
from app.services.attributes import AttributeService
from app.utils import security

mock_pool = MagicMock()
mock_pool.close = AsyncMock()

async def mock_connect_db():
    return mock_pool

mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.keys = AsyncMock(return_value=[])

@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()

async def mock_admin_user():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}

@patch("app.repositories.attributes.AttributeRepository.create", new_callable=AsyncMock)
def test_create_attribute(mock_create, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    mock_create.return_value = {
        "id": 5,
        "name": "Color",
        "value_type": "color",
        "unit": None,
        "created_at": "2023-01-01",
    }

    response = client.post("/api/attributes/", json={"name": "Color", "value_type": "color"})

    assert response.status_code == 201
    assert response.json()["name"] == "Color"

@patch("app.repositories.attributes.AttributeRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.attributes.AttributeRepository.get_color_palette_by_id", new_callable=AsyncMock)
@patch("app.repositories.attributes.AttributeRepository.create_value", new_callable=AsyncMock)
def test_create_attribute_value(mock_create, mock_get_color, mock_get_attr, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    mock_get_attr.return_value = {"id": 5, "value_type": "color"}
    mock_get_color.return_value = {"id": 1, "name": "Red", "hex_code": "#FF0000", "sort_order": 0}

    mock_create.return_value = {
        "id": 100, 
        "attribute_id": 5, 
        "display_value": "Red", 
        "color_hex": "#FF0000", 
        "numeric_value": None,
        "base_color_id": 1,
        "created_at": "2023-01-01"
    }

    payload = {
        "attribute_id": 5,
        "display_value": "Red",
        "color_hex": "#FF0000",
        "base_color_id": 1,
    }
    response = client.post("/api/attributes/values", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 100

def test_create_attribute_invalid_unit(client):
    """unit только для NUMBER"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    response = client.post("/api/attributes/", json={
        "name": "Color", 
        "value_type": "color", 
        "unit": "sm"
    })
    assert response.status_code == 422 # Pydantic error

def test_create_attribute_value_invalid_hex(client):
    """Невалидный hex"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    payload = {"attribute_id": 5, "display_value": "Red", "color_hex": "not-a-hex"}
    response = client.post("/api/attributes/values", json=payload)
    assert response.status_code == 422

@patch("app.repositories.attributes.AttributeRepository.get_by_id", new_callable=AsyncMock)
def test_create_attribute_value_inconsistent_fields(mock_get_attr, client):
    """Попытка создать value с numeric_value для COLOR атрибута"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    
    # Mock NUMBER attribute, but try to create COLOR value
    mock_get_attr.return_value = {"id": 1, "value_type": "number"}
    
    payload = {"attribute_id": 1, "display_value": "Wrong Type", "color_hex": "#FF0000", "numeric_value": 10.5}
    response = client.post("/api/attributes/values", json=payload)
    
    assert response.status_code == 400
    assert " нельзя указывать color_hex" in response.json()["detail"]

@patch("app.services.attributes.invalidate_attr_labels_cache", new_callable=AsyncMock)
@patch("app.services.attributes.invalidate_all_filter_cache", new_callable=AsyncMock)
@patch("app.repositories.attributes.AttributeRepository.update", new_callable=AsyncMock)
@patch("app.repositories.attributes.AttributeRepository.get_values", new_callable=AsyncMock)
@patch("app.repositories.attributes.AttributeRepository.get_by_id", new_callable=AsyncMock)
def test_update_attribute_type_allowed_with_values(
    mock_get_attr, mock_get_vals, mock_update, _filters, _labels, client
):
    """Тип меняется и при наличии значений: их потом перепишет нейронка (NEC-430)."""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    mock_get_attr.return_value = {"id": 1, "value_type": "color", "unit": None}
    mock_get_vals.return_value = [{"id": 10}]
    mock_update.return_value = {
        "id": 1, "name": "Цветовая температура", "value_type": "number",
        "unit": "К", "is_filterable": True, "filter_type": "range",
    }

    response = client.patch("/api/attributes/1", json={"value_type": "number", "unit": "К"})

    assert response.status_code == 200
    assert response.json()["value_type"] == "number"


# --- Последствия смены типа (сервис) ---


async def _sent_patch(current: dict, patch_: AttributeUpdate) -> AttributeUpdate:
    """Что сервис отдал репозиторию на запись."""
    repo = MagicMock(spec=AttributeRepository)
    repo.get_by_id = AsyncMock(return_value=current)
    repo.get_values = AsyncMock(return_value=[{"id": 10}])
    repo.update = AsyncMock(return_value={"id": 1})
    service = AttributeService(repo, AsyncMock())
    with patch("app.services.attributes.invalidate_all_filter_cache", AsyncMock()), \
            patch("app.services.attributes.invalidate_attr_labels_cache", AsyncMock()):
        await service.update_attribute(1, patch_)
    return repo.update.call_args.args[1]


@pytest.mark.asyncio
async def test_type_change_sets_filter_type_and_filterable():
    sent = await _sent_patch(
        {"id": 1, "value_type": "color", "unit": None},
        AttributeUpdate(value_type="number", unit="К"),
    )
    assert sent.value_type == AttributeType.NUMBER
    assert sent.unit == "К"
    assert sent.filter_type == "range"
    assert sent.is_filterable is True


@pytest.mark.asyncio
async def test_leaving_number_clears_unit():
    """Иначе следующая правка упрётся в «Unit можно указывать только для числовых»."""
    sent = await _sent_patch(
        {"id": 1, "value_type": "number", "unit": "мм"},
        AttributeUpdate(value_type="enum"),
    )
    dumped = sent.model_dump(exclude_unset=True)
    assert "unit" in dumped and dumped["unit"] is None
    assert dumped["filter_type"] == "checkbox"


@pytest.mark.asyncio
async def test_change_to_text_leaves_filter_alone():
    """text в фильтры не идёт: включать ему фильтр было бы враньём."""
    sent = await _sent_patch(
        {"id": 1, "value_type": "enum", "unit": None},
        AttributeUpdate(value_type="text"),
    )
    dumped = sent.model_dump(exclude_unset=True)
    assert "filter_type" not in dumped
    assert "is_filterable" not in dumped


@pytest.mark.asyncio
async def test_same_type_is_sent_as_is():
    """Правка единицы у числа — не смена типа, и лишнего в запись не едет."""
    sent = await _sent_patch(
        {"id": 1, "value_type": "number", "unit": "мм"},
        AttributeUpdate(value_type="number", unit="см"),
    )
    assert sent.model_dump(exclude_unset=True) == {"value_type": AttributeType.NUMBER, "unit": "см"}


@pytest.mark.asyncio
async def test_unit_alone_on_non_number_is_rejected():
    """Единица только для NUMBER: попытка указать её на enum отклоняется."""
    repo = MagicMock(spec=AttributeRepository)
    repo.get_by_id = AsyncMock(return_value={"id": 1, "value_type": "enum", "unit": None})
    repo.get_values = AsyncMock(return_value=[])
    service = AttributeService(repo, AsyncMock())
    with patch("app.services.attributes.invalidate_all_filter_cache", AsyncMock()), \
            patch("app.services.attributes.invalidate_attr_labels_cache", AsyncMock()):
        with pytest.raises(HTTPException) as exc_info:
            await service.update_attribute(1, AttributeUpdate(unit="kg"))
    assert exc_info.value.status_code == 400
    assert "Unit можно указывать только для числовых атрибутов" in exc_info.value.detail
    repo.update.assert_not_called()
