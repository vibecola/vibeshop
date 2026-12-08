"""POST /search: тело запроса, коды ответа, соседство с /search/key, мобильная спецификация."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_redis = AsyncMock()

RESULTS = {"results": [{"found": 1, "page": 1, "hits": [{"document": {"id": "70", "name": "ДВЕРЯГИН"}}]}]}


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)), \
         TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def service():
    with patch("app.routers.search_multi.MultiSearchService") as cls:
        inst = cls.return_value
        inst.search = AsyncMock(return_value=RESULTS)
        yield inst


@pytest.mark.parametrize("prefix", ["/api", "/api/v1"])
def test_search_returns_results_as_is(client, service, prefix):
    body = {"searches": [{"collection": "companies", "preset": "mobile_search_companies", "q": "стул"}]}
    r = client.post(f"{prefix}/search", json=body)

    assert r.status_code == 200, r.text
    assert r.json() == RESULTS
    assert r.headers["cache-control"] == "no-store"
    req = service.search.await_args.args[0]
    assert (req.searches[0].collection, req.searches[0].q) == ("companies", "стул")


def test_no_signature_required(client, service):
    r = client.post(
        "/api/search", json={"searches": [{"collection": "projects", "q": "x"}]},
        headers={"X-Timestamp": "1", "X-Signature": "not-a-signature"},
    )
    assert r.status_code == 200


@pytest.mark.parametrize("body", [
    {},
    {"searches": []},
    {"searches": [{"collection": "companies", "q": "x", "num_typos": 2}]},
    {"searches": [{"collection": "products", "q": "x", "filter_by": "is_public:false"}]},
    {"searches": [{"collection": "projects", "q": "x"}], "union": True},
])
def test_invalid_body_is_422(client, service, body):
    assert client.post("/api/search", json=body).status_code == 422
    service.search.assert_not_awaited()


def test_search_key_endpoint_still_answers(client, service):
    """POST /search не должен заслонить GET /search/key того же префикса."""
    with patch("app.routers.search.SearchKeyService") as cls:
        cls.return_value.generate_scoped_key.return_value = {"key": "k", "expires_at": 1, "node_url": "u"}
        assert client.get("/api/search/key").status_code == 200


def test_listed_in_mobile_spec():
    from app.openapi_mobile import build_mobile_openapi

    spec = build_mobile_openapi(app)
    assert "post" in spec["paths"]["/api/v1/search"]


def test_separate_products_search_endpoint_is_gone(client, service):
    """Товары — ветка общего поиска; второго входа в тот же поиск нет."""
    assert client.post("/api/products/search", json={"q": "x"}).status_code in (404, 405)
