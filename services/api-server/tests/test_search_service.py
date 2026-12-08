"""
Тесты для SearchRepository, SearchService и SearchKeyService.

Покрывает:
- SearchKeyService.generate_scoped_key — фильтры по ролям (anonymous, company, specialist)
- SearchRepository.get_distinct_attr_keys — чистый SQL-запрос
- SearchService.get_attr_labels — кеш-хит, кеш-мисс, построение маппинга
- GET /search/key — интеграция (анонимный запрос)
- GET /search/attr-labels — интеграция через FastAPI dependency overrides
"""
import hashlib
import hmac as hmac_lib
import json
import os
import sys
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.repositories.search import SearchRepository
from app.services.search import (
    SearchKeyService,
    SearchLogService,
    SearchService,
    invalidate_attr_labels_cache,
)

# ==================== SearchRepository ====================

# ==================== SearchKeyService ====================

def test_generate_scoped_key_anonymous():
    """Без пользователя фильтр is_public:true встроен в сгенерированный ключ."""
    with patch("app.services.search.settings") as mock_settings:
        mock_settings.TYPESENSE_SEARCH_KEY = "test_master_key_12345678"
        mock_settings.TYPESENSE_API_KEY = None
        mock_settings.TYPESENSE_PUBLIC_URL = None
        mock_settings.TYPESENSE_PROTOCOL = "http"
        mock_settings.TYPESENSE_HOST = "localhost"
        mock_settings.TYPESENSE_PORT = 8108
        service = SearchKeyService()
        result = service.generate_scoped_key()
        assert 'key' in result
        assert 'expires_at' in result
        # Декодируем ключ и проверяем, что он содержит правильный фильтр
        import base64
        decoded = base64.b64decode(result['key']).decode('utf-8')
        assert 'is_public:true' in decoded


def test_generate_scoped_key_company():
    """Компания получает фильтр по company_id."""
    with patch("app.services.search.settings") as mock_settings:
        mock_settings.TYPESENSE_SEARCH_KEY = "test_master_key_12345678"
        mock_settings.TYPESENSE_API_KEY = None
        mock_settings.TYPESENSE_PUBLIC_URL = None
        mock_settings.TYPESENSE_PROTOCOL = "http"
        mock_settings.TYPESENSE_HOST = "localhost"
        mock_settings.TYPESENSE_PORT = 8108
        service = SearchKeyService()
        result = service.generate_scoped_key(user_role="company", company_id=5)
        import base64
        decoded = base64.b64decode(result['key']).decode('utf-8')
        assert 'company_id:=5' in decoded


def test_generate_scoped_key_specialist():
    """Специалист получает фильтр по specialist_id."""
    with patch("app.services.search.settings") as mock_settings:
        mock_settings.TYPESENSE_SEARCH_KEY = "test_master_key_12345678"
        mock_settings.TYPESENSE_API_KEY = None
        mock_settings.TYPESENSE_PUBLIC_URL = None
        mock_settings.TYPESENSE_PROTOCOL = "http"
        mock_settings.TYPESENSE_HOST = "localhost"
        mock_settings.TYPESENSE_PORT = 8108
        service = SearchKeyService()
        result = service.generate_scoped_key(user_role="specialist", specialist_id=3)
        import base64
        decoded = base64.b64decode(result['key']).decode('utf-8')
        assert 'specialist_id:=3' in decoded



def test_generate_scoped_key_company_without_id_falls_back():
    """Компания без company_id получает is_public:true."""
    with patch("app.services.search.settings") as mock_settings:
        mock_settings.TYPESENSE_SEARCH_KEY = "test_master_key_12345678"
        mock_settings.TYPESENSE_API_KEY = None
        mock_settings.TYPESENSE_PUBLIC_URL = None
        mock_settings.TYPESENSE_PROTOCOL = "http"
        mock_settings.TYPESENSE_HOST = "localhost"
        mock_settings.TYPESENSE_PORT = 8108
        service = SearchKeyService()
        result = service.generate_scoped_key(user_role="company", company_id=None)
        import base64
        decoded = base64.b64decode(result['key']).decode('utf-8')
        assert 'is_public:true' in decoded


# ==================== SearchRepository ====================

@pytest.mark.asyncio
async def test_get_distinct_attr_keys_returns_keys():
    """SearchRepository.get_distinct_attr_keys преобразует строки из pool.fetch в список."""
    mock_pool = MagicMock()
    mock_pool.fetch = AsyncMock(return_value=[
        {"name": "Цвет"},
        {"name": "Коллекция"},
        {"name": "Поверхность"},
    ])

    repo = SearchRepository(mock_pool)
    result = await repo.get_distinct_attr_keys()

    assert result == ["Цвет", "Коллекция", "Поверхность"]
    mock_pool.fetch.assert_called_once()
    # Убеждаемся, что SQL обращается к mydb.attributes
    sql_query = mock_pool.fetch.call_args[0][0]
    assert "mydb.attributes" in sql_query


@pytest.mark.asyncio
async def test_get_distinct_attr_keys_empty():
    """SearchRepository.get_distinct_attr_keys возвращает пустой список когда нет строк."""
    mock_pool = MagicMock()
    mock_pool.fetch = AsyncMock(return_value=[])

    repo = SearchRepository(mock_pool)
    result = await repo.get_distinct_attr_keys()

    assert result == []


# ==================== SearchService ====================

@pytest.mark.asyncio
async def test_get_attr_labels_cache_hit():
    """SearchService.get_attr_labels возвращает данные из Redis без обращения к репозиторию."""
    cached_payload = json.dumps({"attr_tsvet": "Цвет", "attr_kollektsiya": "Коллекция"})

    mock_repo = AsyncMock(spec=SearchRepository)
    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=cached_payload)

    service = SearchService(repo=mock_repo, redis=mock_redis)
    result = await service.get_attr_labels()

    assert result == {"attr_tsvet": "Цвет", "attr_kollektsiya": "Коллекция"}
    mock_repo.get_distinct_attr_keys.assert_not_called()
    mock_redis.set.assert_not_called()


@pytest.mark.asyncio
async def test_get_attr_labels_cache_miss_fetches_from_repo():
    """SearchService.get_attr_labels при кеш-промахе читает репозиторий и пишет в Redis."""
    mock_repo = AsyncMock(spec=SearchRepository)
    mock_repo.get_distinct_attr_keys = AsyncMock(return_value=["Цвет", "Коллекция"])

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock()

    service = SearchService(repo=mock_repo, redis=mock_redis)
    result = await service.get_attr_labels()

    assert result == {"attr_tsvet": "Цвет", "attr_kollektsiya": "Коллекция"}
    mock_repo.get_distinct_attr_keys.assert_called_once()

    # Убеждаемся, что результат записан в Redis
    mock_redis.set.assert_called_once()
    set_args = mock_redis.set.call_args
    assert set_args[1]["ex"] == 3600
    written = json.loads(set_args[0][1])
    assert written == {"attr_tsvet": "Цвет", "attr_kollektsiya": "Коллекция"}


@pytest.mark.asyncio
async def test_get_attr_labels_empty_db():
    """SearchService.get_attr_labels возвращает пустой dict когда в БД нет атрибутов."""
    mock_repo = AsyncMock(spec=SearchRepository)
    mock_repo.get_distinct_attr_keys = AsyncMock(return_value=[])

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock()

    service = SearchService(repo=mock_repo, redis=mock_redis)
    result = await service.get_attr_labels()

    assert result == {}


@pytest.mark.asyncio
async def test_get_attr_labels_unknown_key_transliterates():
    """SearchService.get_attr_labels транслитерирует незнакомые ключи."""
    mock_repo = AsyncMock(spec=SearchRepository)
    mock_repo.get_distinct_attr_keys = AsyncMock(return_value=["НовыйАтрибут"])

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock()

    service = SearchService(repo=mock_repo, redis=mock_redis)
    result = await service.get_attr_labels()

    # Ключ должен начинаться с attr_ и содержать транслитерацию
    assert len(result) == 1
    field_name = list(result.keys())[0]
    assert field_name.startswith("attr_")
    assert result[field_name] == "НовыйАтрибут"


# ==================== SearchLogService ====================

@pytest.mark.asyncio
async def test_log_query_dedup_first_call_schedules_work():
    """Первый запрос (IP, q) занимает слот в Redis и планирует фоновую задачу."""
    mock_redis = AsyncMock()
    mock_redis.set_nx = AsyncMock(return_value=True)

    service = SearchLogService(mock_redis)
    with patch("app.services.search._LOG_EXECUTOR") as mock_executor:
        with patch("asyncio.get_event_loop") as mock_get_loop:
            mock_loop = MagicMock()
            mock_get_loop.return_value = mock_loop
            await service.log_query("Диван", "1.2.3.4")

    mock_redis.set_nx.assert_called_once()
    args, kwargs = mock_redis.set_nx.call_args
    assert kwargs.get("ex") == 60 or args[-1] == 60
    mock_loop.run_in_executor.assert_called_once()
    call_args = mock_loop.run_in_executor.call_args[0]
    assert call_args[0] is mock_executor
    assert call_args[2] == "Диван"


@pytest.mark.asyncio
async def test_log_query_dedup_repeat_call_is_skipped():
    """Повторный запрос с тем же (IP, q) в окне дедупликации не планирует новую задачу."""
    mock_redis = AsyncMock()
    mock_redis.set_nx = AsyncMock(return_value=False)

    service = SearchLogService(mock_redis)
    with patch("asyncio.get_event_loop") as mock_get_loop:
        mock_loop = MagicMock()
        mock_get_loop.return_value = mock_loop
        await service.log_query("диван", "1.2.3.4")

    mock_loop.run_in_executor.assert_not_called()


@pytest.mark.asyncio
async def test_log_query_dedup_key_normalizes_case_and_whitespace():
    """Регистр и пробелы по краям не создают отдельный ключ дедупликации."""
    mock_redis = AsyncMock()
    mock_redis.set_nx = AsyncMock(return_value=True)

    service = SearchLogService(mock_redis)
    with patch("app.services.search._LOG_EXECUTOR"):
        with patch("asyncio.get_event_loop") as mock_get_loop:
            mock_get_loop.return_value = MagicMock()
            await service.log_query(" Диван ", "1.2.3.4")
            await service.log_query("диван", "1.2.3.4")

    key_1 = mock_redis.set_nx.call_args_list[0][0][0]
    key_2 = mock_redis.set_nx.call_args_list[1][0][0]
    assert key_1 == key_2


@pytest.mark.asyncio
async def test_log_query_dedup_key_scoped_by_ip():
    """Один и тот же q с разных IP получает разные ключи дедупликации."""
    mock_redis = AsyncMock()
    mock_redis.set_nx = AsyncMock(return_value=True)

    service = SearchLogService(mock_redis)
    with patch("app.services.search._LOG_EXECUTOR"):
        with patch("asyncio.get_event_loop") as mock_get_loop:
            mock_get_loop.return_value = MagicMock()
            await service.log_query("диван", "1.2.3.4")
            await service.log_query("диван", "5.6.7.8")

    key_1 = mock_redis.set_nx.call_args_list[0][0][0]
    key_2 = mock_redis.set_nx.call_args_list[1][0][0]
    assert key_1 != key_2


# ==================== popular_queries: нормализация и запись ====================

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("диван", "Диван"),
        ("  ДИВАН  ", "Диван"),
        # Раньше сюда попадали слова из подсветки документа, а не запрос.
        ("Кровать кровать", "Кровать"),
        ("Кровати кровать", "Кровати"),
        ("Диван диваны", "Диван"),
        ("Смесители смеситель", "Смесители"),
        ("Керамическая плитка плитка", "Керамическая плитка"),
        ("плитка плиточный клей", "Плитка плиточный клей"),
        ("керамогранит керамическая", "Керамогранит керамическая"),
        ("Детскую,", "Детскую"),
        ("Фреска.", "Фреска"),
        ("Бархат)", "Бархат"),
        ("Диван мадрид»", "Диван мадрид"),
        ("Кварц-<mark>винил</mark> spc)", "Кварц-винил spc"),
        ("кварц-винил", "Кварц-винил"),
        ("керамогранит 60x60", "Керамогранит 60x60"),
        ("диван до 100 тысяч", "Диван до 100 тысяч"),
    ],
)
def test_normalize_popular_query_keeps_what_was_typed(raw, expected):
    from app.services.search import normalize_popular_query

    assert normalize_popular_query(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "*",
        "ап",
        "60 60",
        "https://static.tildacdn.com/stor3464/25484b3e.jpg",
        "очень длинный запрос из семи разных слов подряд",
    ],
)
def test_normalize_popular_query_rejects_junk(raw):
    from app.services.search import normalize_popular_query

    assert normalize_popular_query(raw) is None


def _log_client(found_per_branch):
    client = MagicMock()
    client.multi_search.perform.return_value = {
        "results": [{"found": found} for found in found_per_branch]
    }
    popular = client.collections.__getitem__.return_value
    popular.documents.__getitem__.return_value.retrieve.side_effect = Exception("404")
    return client, popular


def test_popular_query_is_stored_as_typed_not_as_highlight():
    from app.services.search import _resolve_and_upsert_popular_query

    client, popular = _log_client([0, 3, 0, 0])
    with patch("app.typesense.client.get_typesense_client", return_value=client):
        _resolve_and_upsert_popular_query("архитектор ")

    popular.documents.upsert.assert_called_once()
    doc = popular.documents.upsert.call_args[0][0]
    assert doc["q"] == "Архитектор"
    assert doc["count"] == 1
    searched = client.multi_search.perform.call_args[0][0]["searches"]
    assert {s["collection"] for s in searched} == {
        "products", "specialists", "projects", "companies",
    }
    assert all(s["filter_by"] == "is_public:true" for s in searched)


def test_popular_query_that_finds_nothing_is_not_stored():
    from app.services.search import _resolve_and_upsert_popular_query

    client, popular = _log_client([0, 0, 0, 0])
    with patch("app.typesense.client.get_typesense_client", return_value=client):
        _resolve_and_upsert_popular_query("ыварпролд")

    popular.documents.upsert.assert_not_called()


# ==================== invalidate_attr_labels_cache ====================

@pytest.mark.asyncio
async def test_invalidate_attr_labels_cache_deletes_redis_key():
    """invalidate_attr_labels_cache вызывает redis.delete с правильным ключом."""
    mock_redis = AsyncMock()
    mock_redis.delete = AsyncMock()

    await invalidate_attr_labels_cache(mock_redis)

    mock_redis.delete.assert_called_once_with("search:attr_labels")


# ==================== Router integration ====================

@pytest.fixture()
def client_with_mock_service():
    """Тестовый клиент с подменённым SearchService через dependency_overrides."""
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.search import get_search_service

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_redis = AsyncMock()

    mock_service = AsyncMock(spec=SearchService)
    mock_service.get_attr_labels = AsyncMock(return_value={
        "attr_tsvet": "Цвет",
        "attr_poverkhnost": "Поверхность",
    })

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_search_service] = lambda: mock_service

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with TestClient(app) as c:
            yield c, mock_service

    app.dependency_overrides.clear()


@pytest.fixture()
def client_with_mock_search_key():
    """Тестовый клиент с замоканным SearchKeyService для GET /search/key."""
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.services.search.settings") as mock_settings:
            mock_settings.TYPESENSE_SEARCH_KEY = "test_master_key_12345678"
            mock_settings.TYPESENSE_API_KEY = None
            mock_settings.TYPESENSE_PUBLIC_URL = None
            mock_settings.TYPESENSE_PROTOCOL = "http"
            mock_settings.TYPESENSE_HOST = "localhost"
            mock_settings.TYPESENSE_PORT = 8108
            with TestClient(app) as c:
                yield c

    app.dependency_overrides.clear()


def test_get_search_key_ignores_hmac_headers(client_with_mock_search_key):
    """GET /search/key принимает HMAC-заголовки старых сборок мобилки.

    Подпись с эндпоинта снята, но мобильный клиент продолжает её слать —
    заголовки должны просто игнорироваться, а не ломать запрос.
    """
    import hashlib
    import hmac as hmac_lib
    import time

    client = client_with_mock_search_key
    ts = int(time.time())
    sig = hmac_lib.new(b"test-secret", str(ts).encode(), hashlib.sha256).hexdigest()

    response = client.get(
        "/api/search/key",
        headers={"X-Timestamp": str(ts), "X-Signature": sig},
    )

    assert response.status_code == 200
    data = response.json()
    assert "key" in data
    assert "expires_at" in data


def test_get_search_key_without_hmac_returns_200(client_with_mock_search_key):
    """GET /search/key без HMAC-заголовков доступен — ключ публичный.

    Подпись защищала только выдачу ключа: дальше клиент час ходит в Typesense
    напрямую, минуя API. Частоту поиска ограничивает nginx перед Typesense.
    """
    client = client_with_mock_search_key
    response = client.get("/api/search/key")
    assert response.status_code == 200
    assert "key" in response.json()


def test_get_search_key_with_garbage_hmac_returns_200(client_with_mock_search_key):
    """Мусорная/протухшая подпись тоже не должна отклонять запрос."""
    client = client_with_mock_search_key
    response = client.get(
        "/api/search/key",
        headers={"X-Timestamp": "0", "X-Signature": "deadbeef"},
    )
    assert response.status_code == 200


def test_get_admin_search_key_with_service_token_returns_200(client_with_mock_search_key):
    """GET /search/key/admin with valid X-Service-Token returns 200."""
    client = client_with_mock_search_key

    with patch("app.config.settings.SERVICE_TOKEN", "service-secret"):
        response = client.get(
            "/api/search/key/admin",
            headers={"X-Service-Token": "service-secret"},
        )

    assert response.status_code == 200
    data = response.json()
    assert "key" in data
    assert "expires_at" in data



def test_get_search_attr_labels_endpoint_returns_mapping(client_with_mock_service):
    """GET /search/attr-labels возвращает маппинг из SearchService."""
    client, mock_service = client_with_mock_service

    response = client.get("/api/search/attr-labels")

    assert response.status_code == 200
    data = response.json()
    assert data["attr_tsvet"] == "Цвет"
    assert data["attr_poverkhnost"] == "Поверхность"
    mock_service.get_attr_labels.assert_called_once()


def test_log_search_query_invalid_key_returns_403(client_with_mock_search_key):
    """POST /search/log с недействительным ключом возвращает 403 и не планирует работу."""
    client = client_with_mock_search_key
    response = client.post(
        "/api/search/log",
        json={"q": "диван", "key": "garbage"},
    )
    assert response.status_code == 403


def test_log_search_query_valid_key_returns_204(client_with_mock_search_key):
    """POST /search/log с валидным ключом логирует запрос и отвечает 204."""
    client = client_with_mock_search_key

    with patch("app.services.search._resolve_and_upsert_popular_query"):
        with patch("app.routers.search.verify_scoped_key", return_value=True):
            response = client.post(
                "/api/search/log",
                json={"q": "диван", "key": "any"},
            )
    assert response.status_code == 204


def test_get_search_attr_labels_endpoint_empty_response(client_with_mock_service):
    """GET /search/attr-labels возвращает пустой объект когда сервис отдаёт пустой dict."""
    client, mock_service = client_with_mock_service
    mock_service.get_attr_labels = AsyncMock(return_value={})

    response = client.get("/api/search/attr-labels")

    assert response.status_code == 200
    assert response.json() == {}


# ==================== HMAC Auth Dependency ====================


def _make_signature(secret: str, timestamp: int) -> str:
    return hmac_lib.new(
        secret.encode(),
        str(timestamp).encode(),
        hashlib.sha256,
    ).hexdigest()


@pytest.mark.asyncio
async def test_hmac_dependency_valid_signature():
    """Валидная подпись и timestamp в окне → нет исключений."""
    from app.utils.hmac_auth import verify_hmac_signature

    ts = int(time.time())
    sig = _make_signature("test-secret", ts)

    mock_request = MagicMock()
    mock_request.headers = {"X-Timestamp": str(ts), "X-Signature": sig}

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock()

    with patch("app.utils.hmac_auth.settings") as s:
        s.MOBILE_HMAC_SECRET = "test-secret"
        await verify_hmac_signature(mock_request, mock_redis)

    mock_redis.set.assert_called_once()
    call_kwargs = mock_redis.set.call_args[1]
    assert call_kwargs["ex"] == 30


@pytest.mark.asyncio
async def test_hmac_dependency_expired_timestamp():
    """Timestamp старше 10 секунд → 401."""
    from fastapi import HTTPException

    from app.utils.hmac_auth import verify_hmac_signature

    ts = int(time.time()) - 15
    sig = _make_signature("test-secret", ts)

    mock_request = MagicMock()
    mock_request.headers = {"X-Timestamp": str(ts), "X-Signature": sig}
    mock_redis = AsyncMock()

    with patch("app.utils.hmac_auth.settings") as s:
        s.MOBILE_HMAC_SECRET = "test-secret"
        with pytest.raises(HTTPException) as exc:
            await verify_hmac_signature(mock_request, mock_redis)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_hmac_dependency_wrong_signature():
    """Неверная подпись → 401."""
    from fastapi import HTTPException

    from app.utils.hmac_auth import verify_hmac_signature

    ts = int(time.time())
    mock_request = MagicMock()
    mock_request.headers = {"X-Timestamp": str(ts), "X-Signature": "deadbeef"}
    mock_redis = AsyncMock()

    with patch("app.utils.hmac_auth.settings") as s:
        s.MOBILE_HMAC_SECRET = "test-secret"
        with pytest.raises(HTTPException) as exc:
            await verify_hmac_signature(mock_request, mock_redis)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_hmac_dependency_replay_blocked():
    """Повторный запрос с той же подписью → 401 (replay attack)."""
    from fastapi import HTTPException

    from app.utils.hmac_auth import verify_hmac_signature

    ts = int(time.time())
    sig = _make_signature("test-secret", ts)

    mock_request = MagicMock()
    mock_request.headers = {"X-Timestamp": str(ts), "X-Signature": sig}

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value="1")

    with patch("app.utils.hmac_auth.settings") as s:
        s.MOBILE_HMAC_SECRET = "test-secret"
        with pytest.raises(HTTPException) as exc:
            await verify_hmac_signature(mock_request, mock_redis)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_hmac_dependency_missing_headers():
    """Отсутствующие заголовки → 401."""
    from fastapi import HTTPException

    from app.utils.hmac_auth import verify_hmac_signature

    mock_request = MagicMock()
    mock_request.headers = {}
    mock_redis = AsyncMock()

    with patch("app.utils.hmac_auth.settings") as s:
        s.MOBILE_HMAC_SECRET = "test-secret"
        with pytest.raises(HTTPException) as exc:
            await verify_hmac_signature(mock_request, mock_redis)

    assert exc.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("secret", ["", "   ", "\r\n"])
async def test_hmac_dependency_rejects_when_secret_not_configured(secret):
    """Пустой MOBILE_HMAC_SECRET → 503, а не пропуск запроса (NEC-465).

    Атака ровно такая: не смонтировался секрет → подпись считается с пустым
    ключом, и её вычисляет кто угодно. Поэтому подпись здесь СОБРАНА ПРАВИЛЬНО
    для того секрета, который стоит у сервера, — до фикса такой запрос
    проходил, и в логах не было ни одной строки «HMAC reject».
    """
    from fastapi import HTTPException

    from app.utils.hmac_auth import verify_hmac_signature

    ts = int(time.time())
    sig = _make_signature(secret, ts)

    mock_request = MagicMock()
    mock_request.headers = {"X-Timestamp": str(ts), "X-Signature": sig}
    mock_redis = AsyncMock()

    with patch("app.utils.hmac_auth.settings") as s:
        s.MOBILE_HMAC_SECRET = secret
        with pytest.raises(HTTPException) as exc:
            await verify_hmac_signature(mock_request, mock_redis)

    # 503, а не 401: сломан сервер, а не клиент. По 401 мобильное приложение
    # уводит пользователя в перелогин, то есть чинило бы не ту проблему.
    assert exc.value.status_code == 503
    # Дальше разбора заголовков дело не дошло — nonce в Redis не записан.
    mock_redis.set.assert_not_called()
