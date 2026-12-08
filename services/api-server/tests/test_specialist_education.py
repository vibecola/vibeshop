"""Тесты для репозитория и сервиса образования специалиста."""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.database import get_db_pool
from app.exceptions import SpecialistNotFound
from app.main import app
from app.redis import get_redis
from app.repositories.specialists import SpecialistRepository
from app.services.specialists import SpecialistService

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.close = AsyncMock()

SAMPLE_EDUCATION_ROW = {
    "id": 1,
    "specialist_id": 10,
    "institution": "МГУ",
    "degree": "Бакалавр",
    "graduation_year": 2018,
    "created_at": "2024-01-15T10:00:00+00:00",
}


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_repository_has_education_methods():
    """SpecialistRepository имеет методы add_education, replace_education, get_education_by_specialist_id."""
    pool = MagicMock()
    repo = SpecialistRepository(pool)
    assert hasattr(repo, "add_education")
    assert hasattr(repo, "replace_education")
    assert hasattr(repo, "get_education_by_specialist_id")


@pytest.mark.asyncio
async def test_service_add_education_raises_if_not_found():
    """add_my_education бросает SpecialistNotFound, если специалист не найден по user_id."""
    mock_repo = AsyncMock()
    mock_repo.get_by_user_id = AsyncMock(return_value=None)

    service = SpecialistService(mock_repo)
    with pytest.raises(SpecialistNotFound):
        await service.add_my_education(user_id=999, records=[{"institution": "МГУ"}])


@pytest.mark.asyncio
async def test_service_replace_my_education_success():
    """replace_my_education вызывает replace_education репозитория с правильными данными."""
    mock_repo = AsyncMock()
    mock_repo.get_by_user_id = AsyncMock(return_value={"id": 10, "user_id": 1})
    mock_repo.replace_education = AsyncMock(return_value=[])

    service = SpecialistService(mock_repo)
    result = await service.replace_my_education(user_id=1, records=[])
    mock_repo.replace_education.assert_called_once_with(10, [])
    assert result == []


def test_post_me_education_unauthorized(client):
    """POST /specialists/me/education без авторизации → 401."""
    resp = client.post("/api/specialists/me/education", json={"education": [{"institution": "МГУ"}]})
    assert resp.status_code == 401


def test_put_me_education_unauthorized(client):
    """PUT /specialists/me/education без авторизации → 401."""
    resp = client.put("/api/specialists/me/education", json={"education": []})
    assert resp.status_code == 401
