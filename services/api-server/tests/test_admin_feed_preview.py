"""Ручка превью ленты: проброс параметров и доступ только админу."""
import json
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest

from app.main import app
from app.routers.admin_feed_preview import feed_preview
from app.utils.admin_auth import require_admin
from tests.route_list import flat_routes


class _UpstreamStub:
    """Минимальное ASGI-приложение вместо самого api-server: запоминает запрос."""

    def __init__(self, status: int = 200, body: bytes = b'{"feed_id": "f", "items": []}'):
        self.status = status
        self.body = body
        self.scope: dict | None = None

    async def __call__(self, scope, receive, send):
        self.scope = scope
        await send({
            "type": "http.response.start",
            "status": self.status,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": self.body})

    @property
    def headers(self) -> dict[str, str]:
        return {k.decode().lower(): v.decode() for k, v in self.scope["headers"]}

    @property
    def query(self) -> dict[str, list[str]]:
        return parse_qs(self.scope["query_string"].decode())


@pytest.mark.asyncio
async def test_calls_the_real_endpoint_unsigned():
    upstream = _UpstreamStub()
    request = SimpleNamespace(app=upstream)

    response = await feed_preview(
        request=request,
        feed=None,
        kind="design",
        scope=None,
        category_id=None,
        room_id=None,
        city_id=None,
        cursor=None,
        limit="20",
        device="dev-phone-1",
    )

    assert response.status_code == 200
    assert json.loads(response.body)["feed_id"] == "f"
    assert upstream.scope["path"] == "/api/v1/projects/feed"
    assert upstream.query == {"kind": ["design"], "limit": ["20"]}
    headers = upstream.headers
    # Ленты подпись не проверяют — секрет приложения прокси больше не трогает.
    assert "x-signature" not in headers
    assert headers["x-device-id"] == "dev-phone-1"


@pytest.mark.asyncio
async def test_forwards_params_as_is_so_errors_come_from_the_endpoint():
    upstream = _UpstreamStub(status=410, body=b'{"detail": "\\u0441\\u0442\\u0430\\u0440\\u043e"}')
    request = SimpleNamespace(app=upstream)

    response = await feed_preview(
        request=request,
        feed=None,
        kind=None,
        scope=None,
        category_id=None,
        room_id=None,
        city_id=None,
        cursor="abc",
        limit="51",
        device=None,
    )

    # limit=51 не отсекается прокси: 422 должен прийти от самой ручки.
    assert upstream.query == {"cursor": ["abc"], "limit": ["51"]}
    assert "x-device-id" not in upstream.headers
    assert response.status_code == 410
    assert json.loads(response.body)["detail"] == "старо"


@pytest.mark.asyncio
async def test_products_feed_forwards_scope_params():
    upstream = _UpstreamStub()
    request = SimpleNamespace(app=upstream)

    response = await feed_preview(
        request=request,
        feed="products",
        kind=None,
        scope="category",
        category_id="42",
        room_id=None,
        city_id="1",
        cursor=None,
        limit="20",
        device=None,
    )

    assert response.status_code == 200
    assert upstream.scope["path"] == "/api/v1/products/feed"
    assert upstream.query == {
        "scope": ["category"],
        "category_id": ["42"],
        "city_id": ["1"],
        "limit": ["20"],
    }


@pytest.mark.asyncio
async def test_no_feed_param_defaults_to_projects():
    upstream = _UpstreamStub()
    request = SimpleNamespace(app=upstream)

    response = await feed_preview(
        request=request,
        feed=None,
        kind=None,
        scope=None,
        category_id=None,
        room_id=None,
        city_id=None,
        cursor=None,
        limit=None,
        device=None,
    )

    assert response.status_code == 200
    assert upstream.scope["path"] == "/api/v1/projects/feed"


@pytest.mark.asyncio
async def test_unknown_feed_name_is_rejected_before_calling_upstream():
    upstream = _UpstreamStub()
    request = SimpleNamespace(app=upstream)

    response = await feed_preview(
        request=request,
        feed="videos",
        kind=None,
        scope=None,
        category_id=None,
        room_id=None,
        city_id=None,
        cursor=None,
        limit=None,
        device=None,
    )

    assert response.status_code == 400
    assert "videos" in json.loads(response.body)["detail"]
    assert upstream.scope is None


@pytest.mark.asyncio
async def test_products_feed_cursor_page():
    upstream = _UpstreamStub()
    request = SimpleNamespace(app=upstream)

    response = await feed_preview(
        request=request,
        feed="products",
        kind=None,
        scope=None,
        category_id=None,
        room_id=None,
        city_id=None,
        cursor="abc",
        limit="5",
        device=None,
    )

    assert response.status_code == 200
    assert upstream.scope["path"] == "/api/v1/products/feed"
    assert upstream.query == {"cursor": ["abc"], "limit": ["5"]}


def test_mounted_in_every_env_and_only_for_admins():
    routes = [r for r in flat_routes(app.routes) if r.path == "/api/admin/feed-preview"]
    # Экран нужен и в проде, поэтому никакой проверки is_dev вокруг роутера.
    assert len(routes) == 1
    # Служебный экран админки — закрыт, как вся админка.
    assert require_admin in [dep.call for dep in routes[0].dependant.dependencies]
