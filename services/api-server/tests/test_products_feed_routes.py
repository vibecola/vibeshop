"""GET /products/feed: параметры, коды ошибок, порядок монтирования, заголовки."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis
from app.routers.oauth import get_mobile_session_optional
from app.services.feed.engine import FeedExpired, FeedPage
from app.services.feed.session import InvalidCursor

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_redis = AsyncMock()

ITEM = {
    "id": 7, "name": "Диван", "company_id": 2, "created_at": "2026-09-01T00:00:00+00:00",
    "product_group_id": 3, "category_id": 11, "price": 1000, "unit": "шт",
    "share_code": "cAbCdEf", "share_url": "https://erablaga.ru/c/cAbCdEf",
    "images": [], "attributes": [], "variants": [],
    "company": {"id": 2, "name": "Мебельщик", "contacts": [], "phones": [], "branches": []},
    "position": 0,
}
PAGE = FeedPage(feed_id="19a2b3c4d5e-0123456789ab", algo="products_v1", items=[ITEM], next_cursor="abc")


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_mobile_session_optional] = lambda: {"oauth_account_id": 42}
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)), \
         TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def engine():
    with patch("app.routers.products_feed.FeedEngine") as cls:
        inst = cls.return_value
        inst.first_page = AsyncMock(return_value=PAGE)
        inst.next_page = AsyncMock(return_value=PAGE)
        yield inst


def test_no_signature_required(client, engine):
    """Подписи нет (см. projects_feed.py): ни свежей, ни мусорной она не требует."""
    assert client.get("/api/products/feed?scope=recommended").status_code == 200
    r = client.get(
        "/api/products/feed?scope=recommended",
        headers={"X-Timestamp": "1", "X-Signature": "not-a-signature"},
    )
    assert r.status_code == 200, r.text


def test_recommended_first_page(client, engine):
    r = client.get("/api/products/feed?scope=recommended&city_id=1&limit=10",
                   headers={"X-Device-Id": "dev-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["algo"] == "products_v1" and body["items"][0]["id"] == 7
    assert body["items"][0]["position"] == 0 and body["next_cursor"] == "abc"
    assert r.headers["cache-control"] == "no-store"
    # Режим и город едут в движок одной строкой.
    assert engine.first_page.await_args.args[1] == "recommended@city:1"
    kwargs = engine.first_page.await_args.kwargs
    assert kwargs["limit"] == 10 and kwargs["device_id"] == "dev-1" and kwargs["account_id"] == 42


def test_category_and_room_scopes_build_their_keys(client, engine):
    client.get("/api/products/feed?scope=category&category_id=42")
    assert engine.first_page.await_args.args[1] == "category:42"
    client.get("/api/products/feed?scope=room&room_id=3&city_id=9")
    assert engine.first_page.await_args.args[1] == "room:3@city:9"


def test_discount_rides_in_the_scope_key_before_the_city(client, engine):
    client.get("/api/products/feed?scope=category&category_id=42&discount=true")
    assert engine.first_page.await_args.args[1] == "category:42@discount"
    client.get("/api/products/feed?scope=recommended&city_id=9&discount=true")
    assert engine.first_page.await_args.args[1] == "recommended@discount@city:9"
    client.get("/api/products/feed?scope=room&room_id=3&discount=false")
    assert engine.first_page.await_args.args[1] == "room:3"


def test_discount_next_to_a_cursor_is_ignored(client, engine):
    """Фильтр уже лежит в курсоре, как город: рядом с cursor параметр ничего не меняет."""
    r = client.get("/api/products/feed?cursor=abc&discount=true")
    assert r.status_code == 200
    assert engine.next_page.await_args.args[1] == "abc"


def test_default_limit_comes_from_settings(client, engine):
    client.get("/api/products/feed?scope=recommended")
    assert engine.first_page.await_args.kwargs["limit"] == 20


def test_cursor_page_does_not_rebuild_the_scope(client, engine):
    r = client.get("/api/products/feed?cursor=abc&limit=5")
    assert r.status_code == 200
    assert engine.next_page.await_args.args[1] == "abc"
    assert engine.next_page.await_args.kwargs["limit"] == 5


@pytest.mark.parametrize("query,detail_part", [
    ("scope=recommended&cursor=abc", "либо"),          # и то и другое
    ("", "scope"),                                      # ни того ни другого
    ("scope=category", "category_id"),                  # категория без id
    ("scope=room", "room_id"),                          # комната без id
    ("scope=recommended&category_id=42", "category_id"),  # подборке id не нужен
    ("scope=category&category_id=42&room_id=3", "room_id"),
])
def test_parameter_errors_are_400_with_a_russian_detail(client, engine, query, detail_part):
    r = client.get(f"/api/products/feed?{query}")
    assert r.status_code == 400, r.text
    assert detail_part in r.json()["detail"]


@pytest.mark.parametrize("query", [
    "scope=nonsense", "scope=recommended&limit=0", "scope=recommended&limit=51",
    "scope=category&category_id=abc",
    # Выше int32 asyncpg отвечал DataError, то есть 500.
    "scope=category&category_id=3000000000",
    "scope=room&room_id=3000000000",
    "scope=recommended&city_id=3000000000",
    "scope=recommended&discount=maybe",
])
def test_validation_errors_are_422(client, engine, query):
    assert client.get(f"/api/products/feed?{query}").status_code == 422


def test_expired_cursor_is_410(client, engine):
    engine.next_page.side_effect = FeedExpired
    r = client.get("/api/products/feed?cursor=old")
    assert r.status_code == 410 and "заново" in r.json()["detail"]


def test_broken_cursor_is_400(client, engine):
    engine.next_page.side_effect = InvalidCursor("плохой")
    r = client.get("/api/products/feed?cursor=@@@")
    assert r.status_code == 400


def test_feed_is_not_swallowed_by_the_share_code_route(client, engine):
    """GET /products/{product_ref} разбирает путь как share-код: если роутер
    ленты смонтирован позже, слово feed уедет в него и ответит 404."""
    assert client.get("/api/products/feed?scope=recommended").status_code == 200
    assert client.get("/api/v1/products/feed?scope=recommended").status_code == 200
