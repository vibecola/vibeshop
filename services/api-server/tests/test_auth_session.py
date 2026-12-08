"""GET /api/auth/session — гость получает 200, а не 401.

Страница входа спрашивает её при каждой загрузке. Любой 401 здесь вернул бы
ровно то, от чего ручка заводилась: CrowdSec банил гостя за пару F5.
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.utils.security import get_current_user_optional


@pytest.fixture
def client_as():
    def make(user: dict | None) -> TestClient:
        app.dependency_overrides[get_current_user_optional] = lambda: user
        return TestClient(app)

    yield make
    app.dependency_overrides.pop(get_current_user_optional, None)


def test_guest_without_cookies_gets_200(client_as):
    resp = client_as(None).get("/api/auth/session")

    assert resp.status_code == 200
    assert resp.json() == {"authenticated": False, "refreshable": False}


def test_expired_access_with_refresh_cookie_is_refreshable(client_as):
    resp = client_as(None).get("/api/auth/session", cookies={"refresh_token": "ref"})

    assert resp.status_code == 200
    assert resp.json() == {"authenticated": False, "refreshable": True}


def test_live_session_is_authenticated(client_as):
    user = {"id": 7, "username": "u", "user_type": "company"}
    resp = client_as(user).get(
        "/api/auth/session", cookies={"access_token": "acc", "refresh_token": "ref"}
    )

    assert resp.status_code == 200
    assert resp.json() == {"authenticated": True, "refreshable": True}


def test_probe_does_not_rotate_or_touch_cookies(client_as):
    """GET не ротирует пару: ротация без браузерного лока — это гонка вкладок."""
    resp = client_as(None).get("/api/auth/session", cookies={"refresh_token": "ref"})

    assert resp.headers.get_list("set-cookie") == []


def test_not_mounted_under_v1(client_as):
    """Под /api/v1/auth браузер refresh-куку не принесёт — ответ там был бы ложью."""
    resp = client_as(None).get("/api/v1/auth/session")

    assert resp.status_code == 404
