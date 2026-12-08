"""GET /projects/feed: параметры, коды ошибок, порядок монтирования, заголовки."""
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

PAGE = FeedPage(feed_id="19a2b3c4d5e-0123456789ab", algo="projects_v1", items=[{
    "id": 1, "kind": "design", "title": "Дом", "description": None, "images": [],
    "author": {"type": "platform", "id": None, "name": "Благоустрой", "avatar_url": None, "is_verified": True},
    "attributes": [], "product_count": 0, "share_code": "iAbCdEf",
    "share_url": "https://erablaga.ru/i/iAbCdEf", "position": 0,
}], next_cursor="abc")


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_mobile_session_optional] = lambda: {"oauth_account_id": 42}
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)), \
         TestClient(app) as c:
        yield c


@pytest.fixture
def engine():
    with patch("app.routers.projects_feed.FeedEngine") as cls:
        inst = cls.return_value
        inst.first_page = AsyncMock(return_value=PAGE)
        inst.next_page = AsyncMock(return_value=PAGE)
        yield inst


def test_first_page_by_kind(client, engine):
    r = client.get("/api/projects/feed?kind=design&limit=10", headers={"X-Device-Id": "dev-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["feed_id"] == PAGE.feed_id and body["algo"] == "projects_v1"
    assert body["items"][0]["position"] == 0 and body["next_cursor"] == "abc"
    assert r.headers["cache-control"] == "no-store"
    kwargs = engine.first_page.await_args.kwargs
    assert engine.first_page.await_args.args[1] == "design"
    assert kwargs["limit"] == 10 and kwargs["device_id"] == "dev-1" and kwargs["account_id"] == 42


def test_default_limit_is_twenty(client, engine):
    client.get("/api/projects/feed?kind=interior")
    assert engine.first_page.await_args.kwargs["limit"] == 20


def test_next_page_by_cursor_passes_limit(client, engine):
    r = client.get("/api/projects/feed?cursor=abc&limit=30")
    assert r.status_code == 200
    assert engine.next_page.await_args.args[1] == "abc"
    assert engine.next_page.await_args.kwargs["limit"] == 30


def test_kind_and_cursor_together_is_400(client, engine):
    r = client.get("/api/projects/feed?kind=design&cursor=abc")
    assert r.status_code == 400
    assert "kind" in r.json()["detail"] and "cursor" in r.json()["detail"]


def test_neither_kind_nor_cursor_is_400(client, engine):
    assert client.get("/api/projects/feed").status_code == 400


def test_unknown_kind_is_422(client, engine):
    assert client.get("/api/projects/feed?kind=kitchen").status_code == 422


@pytest.mark.parametrize("limit", [0, 51])
def test_limit_out_of_range_is_422(client, engine, limit):
    assert client.get(f"/api/projects/feed?kind=design&limit={limit}").status_code == 422


def test_expired_cursor_is_410(client, engine):
    engine.next_page.side_effect = FeedExpired()
    r = client.get("/api/projects/feed?cursor=old")
    assert r.status_code == 410
    assert "устарела" in r.json()["detail"]


def test_invalid_cursor_is_400(client, engine):
    engine.next_page.side_effect = InvalidCursor("x")
    assert client.get("/api/projects/feed?cursor=zzz").status_code == 400


def test_feed_is_not_swallowed_by_project_ref_route(client, engine):
    """`feed` не должен разбираться как share-код в GET /projects/{project_ref}."""
    r = client.get("/api/projects/feed?kind=design")
    assert r.status_code == 200
    engine.first_page.assert_awaited_once()


def test_feed_is_served_under_v1_too(client, engine):
    assert client.get("/api/v1/projects/feed?kind=design").status_code == 200


def test_no_signature_required(client, engine):
    """Подписи нет: запрос без X-Timestamp/X-Signature получает ленту.

    Две подписи без nonce в одну секунду совпадали, и защита от повтора
    отбивала три из четырёх табов «Идей». Фикстура `client` подпись не
    подменяет — вернись проверка, этот тест и все выше получат 401/503.
    """
    r = client.get("/api/projects/feed?kind=design")
    assert r.status_code == 200, r.text


def test_old_builds_signature_headers_are_ignored(client, engine):
    """Старые сборки шлют подпись дальше — мусорная подпись не мешает."""
    r = client.get(
        "/api/projects/feed?kind=design",
        headers={"X-Timestamp": "1", "X-Signature": "not-a-signature"},
    )
    assert r.status_code == 200, r.text
