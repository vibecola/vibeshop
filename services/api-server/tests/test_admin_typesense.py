"""
Тесты для admin-эндпоинтов управления Typesense.

Покрывает:
- TypesenseAdminService.setup_collections — успех, ошибка создания, фильтр по именам
- TypesenseAdminService.reindex — успех, ошибка, фильтр по именам
- POST /admin/typesense/setup-collections — 200, 403, 422 (валидация)
- POST /admin/typesense/reindex — 200, 403, 422 (валидация)
"""
from __future__ import annotations

import asyncio
import os
import sys
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.models.typesense_admin import (
    ALL_COLLECTIONS,
    REINDEXABLE_COLLECTIONS,
    TypesenseReindexRequest,
    TypesenseSetupRequest,
)
from app.services.typesense_admin import ReindexJob, TypesenseAdminService

# ══════════════════════════════════════════════════════════════════════════════
# Вспомогательные объекты
# ══════════════════════════════════════════════════════════════════════════════

def _make_mock_ts_client(delete_side_effect=None, create_side_effect=None):
    """Создаёт мок Typesense-клиента."""
    client = MagicMock()
    collection_mock = MagicMock()

    if delete_side_effect:
        collection_mock.delete.side_effect = delete_side_effect
    if create_side_effect:
        client.collections.create.side_effect = create_side_effect

    client.collections.__getitem__ = MagicMock(return_value=collection_mock)
    return client



def _all_reindex_functions_patched(fake) -> ExitStack:
    """Подменяет функции переиндексации всех коллекций разом.

    Имя функции выводится из имени коллекции, а не перечисляется: список,
    записанный здесь второй раз, отстал бы от моделей — ровно так и вышло с
    video_posts.
    """
    stack = ExitStack()
    for name in REINDEXABLE_COLLECTIONS:
        stack.enter_context(
            patch(f"app.typesense.reindex.reindex_{name}", side_effect=fake)
        )
    return stack


# ══════════════════════════════════════════════════════════════════════════════
# TypesenseAdminService — setup_collections
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_setup_collections_all_success():
    """setup_collections(None) пересоздаёт все коллекции и возвращает all-success."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    mock_client = _make_mock_ts_client()

    with patch("app.services.typesense_admin.get_typesense_client", return_value=mock_client):
        with patch("app.services.typesense_admin.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
            mock_thread.return_value = None
            result = await service.setup_collections(collections=None)

    # У каждого имени из ALL_COLLECTIONS есть схема: "orders" из списка убран
    # вместе с моделями, а лишнее имя означало бы отказ «схема не найдена» на
    # ровном месте.
    assert result.total_success == len(ALL_COLLECTIONS)
    assert result.total_errors == 0
    assert len(result.results) == len(ALL_COLLECTIONS)
    assert all(r.success for r in result.results)


@pytest.mark.asyncio
async def test_setup_collections_filtered():
    """setup_collections(['products', 'specialists']) пересоздаёт только указанные коллекции."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)
    mock_client = _make_mock_ts_client()

    with patch("app.services.typesense_admin.get_typesense_client", return_value=mock_client):
        with patch("app.services.typesense_admin.asyncio.to_thread", new_callable=AsyncMock) as mock_thread:
            mock_thread.return_value = None
            result = await service.setup_collections(collections=["products", "specialists"])

    assert result.total_success == 2
    assert result.total_errors == 0
    collection_names = [r.collection for r in result.results]
    assert collection_names == ["products", "specialists"]


@pytest.mark.asyncio
async def test_setup_collections_create_error_captured():
    """setup_collections фиксирует ошибку создания и продолжает остальные коллекции."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    call_count = 0

    async def to_thread_side_effect(fn, *args, **kwargs):
        nonlocal call_count
        # Вызовы: delete(products), create(products), delete(specialists), create(specialists)
        # create(products) бросает исключение (вызов #2)
        call_count += 1
        if call_count == 2:
            raise RuntimeError("Ошибка подключения к Typesense")
        return None

    with patch("app.services.typesense_admin.get_typesense_client", return_value=_make_mock_ts_client()):
        with patch("app.services.typesense_admin.asyncio.to_thread", side_effect=to_thread_side_effect):
            result = await service.setup_collections(collections=["products", "specialists"])

    assert result.total_errors == 1
    assert result.total_success == 1

    products_result = next(r for r in result.results if r.collection == "products")
    assert products_result.success is False
    assert "Ошибка подключения к Typesense" in (products_result.error or "")

    specialists_result = next(r for r in result.results if r.collection == "specialists")
    assert specialists_result.success is True


@pytest.mark.asyncio
async def test_setup_collections_delete_failure_does_not_abort():
    """Ошибка при удалении коллекции не прерывает создание (коллекция может не существовать)."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    call_count = 0

    async def to_thread_side_effect(fn, *args, **kwargs):
        nonlocal call_count
        call_count += 1
        # delete(products) бросает — это нормально
        if call_count == 1:
            raise Exception("ObjectNotFound")
        return None

    with patch("app.services.typesense_admin.get_typesense_client", return_value=_make_mock_ts_client()):
        with patch("app.services.typesense_admin.asyncio.to_thread", side_effect=to_thread_side_effect):
            result = await service.setup_collections(collections=["products"])

    # create должен был вызваться, несмотря на ошибку delete
    assert result.total_success == 1
    assert result.total_errors == 0


# ══════════════════════════════════════════════════════════════════════════════
# TypesenseAdminService — reindex
# ══════════════════════════════════════════════════════════════════════════════

# Коллекции, для которых реально существует функция переиндексации. Теперь это
# ровно REINDEXABLE_COLLECTIONS: "orders" из моделей убран (функции для него нет
# с 868de63, и reindex(None) из-за него падал AttributeError), а video_posts,
# наоборот, есть и раньше в этом списке не значился.
_IMPLEMENTED_REINDEXABLE = list(REINDEXABLE_COLLECTIONS)


@pytest.mark.asyncio
async def test_reindex_all_implemented_collections():
    """reindex со списком реализованных коллекций запускает каждую функцию."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    async def fake_reindex(pool):
        return 50, 0

    with _all_reindex_functions_patched(fake_reindex):
        result = await service.reindex(collections=list(_IMPLEMENTED_REINDEXABLE))

    assert result.total_indexed == len(_IMPLEMENTED_REINDEXABLE) * 50
    assert result.total_errors == 0
    assert len(result.results) == len(_IMPLEMENTED_REINDEXABLE)
    collection_names = {r.collection for r in result.results}
    assert collection_names == set(_IMPLEMENTED_REINDEXABLE)


@pytest.mark.asyncio
async def test_reindex_filtered_collections():
    """reindex(['products']) запускает только products."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    async def fake_reindex(pool):
        return 100, 3

    with patch("app.typesense.reindex.reindex_products", side_effect=fake_reindex):
        result = await service.reindex(collections=["products"])

    assert len(result.results) == 1
    assert result.results[0].collection == "products"
    assert result.results[0].indexed == 100
    assert result.results[0].errors == 3
    assert result.total_indexed == 100
    assert result.total_errors == 3


@pytest.mark.asyncio
async def test_reindex_partial_error_captured():
    """reindex изолирует исключение одной коллекции и продолжает остальные."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    async def ok_reindex(pool):
        return 10, 0

    async def failing_reindex(pool):
        raise RuntimeError("Недоступен Typesense")

    with _all_reindex_functions_patched(ok_reindex), \
         patch("app.typesense.reindex.reindex_products", side_effect=failing_reindex):
        result = await service.reindex(collections=list(_IMPLEMENTED_REINDEXABLE))

    products_result = next(r for r in result.results if r.collection == "products")
    assert products_result.indexed == 0
    assert products_result.errors == -1  # маркер критической ошибки

    assert result.total_indexed == (len(_IMPLEMENTED_REINDEXABLE) - 1) * 10


@pytest.mark.asyncio
async def test_reindex_passes_pool_to_functions():
    """reindex передаёт правильный pool каждой функции переиндексации."""
    mock_pool = MagicMock()
    service = TypesenseAdminService(pool=mock_pool)

    received_pools = []

    async def capturing_reindex(pool):
        received_pools.append(pool)
        return 5, 0

    with patch("app.typesense.reindex.reindex_products", side_effect=capturing_reindex):
        await service.reindex(collections=["products"])

    assert len(received_pools) == 1
    assert received_pools[0] is mock_pool


# ══════════════════════════════════════════════════════════════════════════════
# Pydantic-валидация моделей
# ══════════════════════════════════════════════════════════════════════════════

def test_setup_request_none_is_valid():
    """TypesenseSetupRequest с collections=None проходит валидацию."""
    req = TypesenseSetupRequest(collections=None)
    assert req.collections is None


def test_setup_request_valid_collections():
    """TypesenseSetupRequest с корректным списком проходит валидацию."""
    req = TypesenseSetupRequest(collections=["products", "catalog"])
    assert req.collections == ["products", "catalog"]


def test_setup_request_unknown_collection_raises():
    """TypesenseSetupRequest с неизвестной коллекцией выбрасывает ValidationError."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError) as exc_info:
        TypesenseSetupRequest(collections=["unknown_collection"])
    assert "unknown_collection" in str(exc_info.value)


def test_setup_request_empty_list_raises():
    """TypesenseSetupRequest с пустым списком выбрасывает ValidationError."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        TypesenseSetupRequest(collections=[])


def test_reindex_request_popular_queries_not_allowed():
    """TypesenseReindexRequest не принимает popular_queries (не переиндексируется)."""
    from pydantic import ValidationError
    with pytest.raises(ValidationError) as exc_info:
        TypesenseReindexRequest(collections=["popular_queries"])
    assert "popular_queries" in str(exc_info.value)


def test_reindex_request_valid():
    """TypesenseReindexRequest с допустимыми коллекциями проходит валидацию."""
    req = TypesenseReindexRequest(collections=["products", "projects"])
    assert req.collections == ["products", "projects"]


# ══════════════════════════════════════════════════════════════════════════════
# Router — интеграционные тесты через FastAPI dependency overrides
# ══════════════════════════════════════════════════════════════════════════════

@pytest.fixture()
def admin_client():
    """
    TestClient с подменённым TypesenseAdminService и get_current_user.
    Возвращает (client, mock_service).
    """
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.admin import get_typesense_admin_service
    from app.utils.security import get_current_user_optional

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()

    mock_redis = AsyncMock()
    mock_redis.aclose = AsyncMock()

    mock_service = AsyncMock(spec=TypesenseAdminService)

    # Дефолтные возвращаемые значения
    from app.models.typesense_admin import (
        CollectionReindexResult,
        CollectionSetupResult,
        TypesenseReindexResponse,
        TypesenseSetupResponse,
    )
    mock_service.setup_collections.return_value = TypesenseSetupResponse(
        results=[
            CollectionSetupResult(collection="products", success=True),
            CollectionSetupResult(collection="specialists", success=True),
        ],
        total_success=2,
        total_errors=0,
    )
    mock_service.reindex.return_value = TypesenseReindexResponse(
        results=[
            CollectionReindexResult(collection="products", indexed=150, errors=0),
        ],
        total_indexed=150,
        total_errors=0,
    )

    async def mock_admin_user(request=None):
        return {"id": 1, "username": "admin", "user_type": "admin"}

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_typesense_admin_service] = lambda: mock_service
    app.dependency_overrides[get_current_user_optional] = mock_admin_user

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
        with TestClient(app) as c:
            yield c, mock_service

    app.dependency_overrides.clear()


# ─── setup-collections ────────────────────────────────────────────────────────

def test_setup_collections_as_admin_returns_200(admin_client):
    """POST /admin/typesense/setup-collections с admin-токеном возвращает 200."""
    # Токен уже установлен на уровне клиента в фикстуре
    client, mock_service = admin_client

    response = client.post(
        "/api/admin/typesense/setup-collections",
        json={},
    )

    assert response.status_code == 200
    data = response.json()
    assert "results" in data
    assert "total_success" in data
    assert "total_errors" in data
    mock_service.setup_collections.assert_called_once_with(None)


def test_setup_collections_with_filter_passes_list(admin_client):
    """setup-collections передаёт отфильтрованный список в сервис."""
    client, mock_service = admin_client

    response = client.post(
        "/api/admin/typesense/setup-collections",
        json={"collections": ["products", "catalog"]},
    )

    assert response.status_code == 200
    mock_service.setup_collections.assert_called_once_with(["products", "catalog"])


def test_setup_collections_unauthorized_returns_401():
    """POST /admin/typesense/setup-collections без авторизации возвращает 401."""
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.admin import get_typesense_admin_service

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_redis = AsyncMock()
    mock_service = AsyncMock(spec=TypesenseAdminService)

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_typesense_admin_service] = lambda: mock_service
    # Не переопределяем get_current_user → реальная функция вернёт 401

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
        with TestClient(app, raise_server_exceptions=False) as c:
            response = c.post("/api/admin/typesense/setup-collections", json={})

    app.dependency_overrides.clear()
    assert response.status_code == 401


def test_setup_collections_non_admin_returns_403(admin_client):
    """POST /admin/typesense/setup-collections с non-admin ролью возвращает 403."""
    from app.main import app
    from app.utils.security import get_current_user_optional

    client, _ = admin_client

    async def mock_specialist_user(request=None):
        return {"id": 42, "username": "regular_user", "user_type": "specialist"}

    app.dependency_overrides[get_current_user_optional] = mock_specialist_user

    response = client.post(
        "/api/admin/typesense/setup-collections",
        json={},
    )

    # Восстанавливаем admin-пользователя для последующих тестов фикстуры
    async def mock_admin_user(request=None):
        return {"id": 1, "username": "admin", "user_type": "admin"}
    app.dependency_overrides[get_current_user_optional] = mock_admin_user

    assert response.status_code == 403


def test_setup_collections_invalid_collection_returns_422(admin_client):
    """POST /admin/typesense/setup-collections с неизвестной коллекцией возвращает 422."""
    client, _ = admin_client

    response = client.post(
        "/api/admin/typesense/setup-collections",
        json={"collections": ["nonexistent"]},
    )

    assert response.status_code == 422


# ─── reindex ──────────────────────────────────────────────────────────────────

def test_reindex_as_admin_returns_200(admin_client):
    """POST /admin/typesense/reindex с admin-токеном возвращает 200 с counts."""
    client, mock_service = admin_client

    response = client.post(
        "/api/admin/typesense/reindex",
        json={},
    )

    assert response.status_code == 200
    data = response.json()
    assert "results" in data
    assert "total_indexed" in data
    assert "total_errors" in data
    assert data["total_indexed"] == 150
    mock_service.reindex.assert_called_once_with(None)


def test_reindex_with_filter_passes_list(admin_client):
    """reindex передаёт отфильтрованный список в сервис."""
    client, mock_service = admin_client

    response = client.post(
        "/api/admin/typesense/reindex",
        json={"collections": ["products"]},
    )

    assert response.status_code == 200
    mock_service.reindex.assert_called_once_with(["products"])


def test_reindex_unauthorized_returns_401():
    """POST /admin/typesense/reindex без авторизации возвращает 401."""
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.admin import get_typesense_admin_service

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_redis = AsyncMock()
    mock_service = AsyncMock(spec=TypesenseAdminService)

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_typesense_admin_service] = lambda: mock_service

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
        with TestClient(app, raise_server_exceptions=False) as c:
            response = c.post("/api/admin/typesense/reindex", json={})

    app.dependency_overrides.clear()
    assert response.status_code == 401


def test_reindex_non_admin_returns_403(admin_client):
    """POST /admin/typesense/reindex с company-ролью возвращает 403."""
    from app.main import app
    from app.utils.security import get_current_user_optional

    client, _ = admin_client

    async def mock_company_user(request=None):
        return {"id": 42, "username": "company_user", "user_type": "company"}

    app.dependency_overrides[get_current_user_optional] = mock_company_user

    response = client.post(
        "/api/admin/typesense/reindex",
        json={},
    )

    assert response.status_code == 403
    # Восстанавливаем admin-пользователя для последующих тестов фикстуры
    async def mock_admin_user(request=None):
        return {"id": 1, "username": "admin", "user_type": "admin"}
    app.dependency_overrides[get_current_user_optional] = mock_admin_user


def test_reindex_popular_queries_returns_422(admin_client):
    """POST /admin/typesense/reindex с popular_queries возвращает 422."""
    client, _ = admin_client

    response = client.post(
        "/api/admin/typesense/reindex",
        json={"collections": ["popular_queries"]},
    )

    assert response.status_code == 422


def test_reindex_empty_collections_list_returns_422(admin_client):
    """POST /admin/typesense/reindex с пустым списком коллекций возвращает 422."""
    client, _ = admin_client

    response = client.post(
        "/api/admin/typesense/reindex",
        json={"collections": []},
    )

    assert response.status_code == 422


# ══════════════════════════════════════════════════════════════════════════════
# Фоновая переиндексация: ReindexJob
# ══════════════════════════════════════════════════════════════════════════════

async def _drain(job: ReindexJob) -> None:
    """Дождаться конца работы, не заглядывая в её задачу."""
    while job.running:
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_reindex_default_covers_every_reindexable_collection():
    """reindex(None) проходит по всем коллекциям и больше не падает на orders."""
    service = TypesenseAdminService(pool=MagicMock())

    async def fake_reindex(pool, on_progress=None):
        return 7, 0

    with _all_reindex_functions_patched(fake_reindex):
        result = await service.reindex(collections=None)

    assert {r.collection for r in result.results} == set(REINDEXABLE_COLLECTIONS)
    assert result.total_indexed == 7 * len(REINDEXABLE_COLLECTIONS)


@pytest.mark.asyncio
async def test_job_reports_progress_and_finishes():
    """Работа рассказывает ход по коллекции и заканчивается с итогом."""
    service = TypesenseAdminService(pool=MagicMock())
    job = ReindexJob()

    async def fake_reindex(pool, on_progress=None):
        on_progress(0, 10)
        on_progress(10, 10)
        return 10, 0

    with patch("app.typesense.reindex.reindex_catalog", side_effect=fake_reindex):
        first = job.start(service, ["catalog"], started_by="admin")
        assert first.status == "running"
        assert [r.status for r in first.collections] == ["pending"]
        await _drain(job)

    final = job.status()
    assert final.status == "done"
    assert final.total_indexed == 10
    assert final.finished_at is not None
    row = final.collections[0]
    assert (row.status, row.done, row.total, row.indexed) == ("done", 10, 10, 10)


@pytest.mark.asyncio
async def test_job_is_busy_until_the_work_ends():
    """Пока работа идёт, `running` отвечает True — на этом стоит отказ 409."""
    service = TypesenseAdminService(pool=MagicMock())
    job = ReindexJob()
    release = asyncio.Event()

    async def slow_reindex(pool, on_progress=None):
        await release.wait()
        return 1, 0

    with patch("app.typesense.reindex.reindex_catalog", side_effect=slow_reindex):
        job.start(service, ["catalog"], started_by=None)
        await asyncio.sleep(0)
        assert job.running is True
        release.set()
        await _drain(job)

    assert job.running is False
    assert job.status().status == "done"


@pytest.mark.asyncio
async def test_job_marks_only_the_broken_collection_failed():
    """Падение одной коллекции не отменяет остальные и видно на её строке."""
    service = TypesenseAdminService(pool=MagicMock())
    job = ReindexJob()

    async def ok_reindex(pool, on_progress=None):
        return 3, 0

    async def broken_reindex(pool, on_progress=None):
        raise RuntimeError("Typesense недоступен")

    with patch("app.typesense.reindex.reindex_catalog", side_effect=ok_reindex), \
         patch("app.typesense.reindex.reindex_products", side_effect=broken_reindex):
        job.start(service, ["catalog", "products"], started_by=None)
        await _drain(job)

    rows = {r.collection: r for r in job.status().collections}
    assert rows["catalog"].status == "done"
    assert rows["products"].status == "failed"
    assert "Typesense" in (rows["products"].error or "")


def test_reindex_request_orders_not_allowed():
    """orders больше не значится переиндексируемой: функции для него нет."""
    with pytest.raises(ValueError):
        TypesenseReindexRequest(collections=["orders"])


# ─── Router: запуск и статус ──────────────────────────────────────────────────

def test_start_reindex_returns_202_and_running_state(admin_client):
    """POST /admin/typesense/reindex/start отвечает сразу, не дожидаясь работы."""
    client, _ = admin_client

    with patch("app.routers.admin.get_reindex_job", return_value=ReindexJob()):
        response = client.post(
            "/api/admin/typesense/reindex/start",
            json={"collections": ["catalog"]},
        )

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "running"
    assert [c["collection"] for c in body["collections"]] == ["catalog"]
    # Всего документов ещё не считали, и ноль здесь означал бы «их нет».
    assert body["collections"][0]["total"] is None


def test_start_reindex_while_running_returns_409(admin_client):
    """Вторая работа поверх идущей не запускается."""
    client, _ = admin_client
    busy = MagicMock()
    busy.running = True

    with patch("app.routers.admin.get_reindex_job", return_value=busy):
        response = client.post("/api/admin/typesense/reindex/start", json={})

    assert response.status_code == 409
    busy.start.assert_not_called()


def test_reindex_status_returns_idle_before_any_run(admin_client):
    """GET /admin/typesense/reindex/status отвечает и до первого запуска."""
    client, _ = admin_client

    with patch("app.routers.admin.get_reindex_job", return_value=ReindexJob()):
        response = client.get("/api/admin/typesense/reindex/status")

    assert response.status_code == 200
    assert response.json()["status"] == "idle"
