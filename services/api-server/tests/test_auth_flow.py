"""Интеграционные тесты auth flow: login → refresh → logout."""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

os.environ.setdefault("JWT_SECRET_KEY", "test-secret")
os.environ.setdefault("ADMIN_TOKEN", "test-admin")
os.environ.setdefault("DB_PASSWORD", "test-pass")

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_conn = AsyncMock()
mock_conn.execute.return_value = "1"
mock_acquire = MagicMock()
mock_acquire.__aenter__ = AsyncMock(return_value=mock_conn)
mock_acquire.__aexit__ = AsyncMock(return_value=None)
mock_pool.acquire.return_value = mock_acquire

async def mock_connect_db():
    return mock_pool

with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.users import get_session_service
    from app.utils.security import get_current_user

mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()


@pytest.fixture
def mock_session_svc():
    svc = MagicMock()
    svc.create_session_pair = AsyncMock(return_value=("acc_token_abc", "ref_token_xyz"))
    svc.revoke_session = AsyncMock()
    svc.refresh = AsyncMock(return_value=("new_acc_token", "new_ref_token"))
    return svc


@pytest.fixture
def client(mock_session_svc):
    app.dependency_overrides[get_db_pool] = lambda request=None: mock_pool
    app.dependency_overrides[get_redis] = lambda request=None: mock_redis
    app.dependency_overrides[get_session_service] = lambda: mock_session_svc

    with patch("app.main.connect_db", mock_connect_db):
        from fastapi.testclient import TestClient
        with TestClient(app) as c:
            yield c

    app.dependency_overrides.clear()


def test_login_sets_both_cookies(client, mock_session_svc):
    with patch(
        "app.services.users.UserService.authenticate_user",
        new=AsyncMock(return_value=("acc_token_abc", "ref_token_xyz")),
    ), patch("app.routers.users.verify_captcha", new=AsyncMock(return_value=None)):
        resp = client.post("/api/auth", json={"username": "u", "password": "p"})

    assert resp.status_code == 200
    assert "access_token" in resp.cookies
    assert "refresh_token" in resp.cookies


def test_refresh_returns_new_cookies(client, mock_session_svc):
    resp = client.post(
        "/api/auth/refresh",
        cookies={"refresh_token": "old_ref_token"},
    )
    assert resp.status_code == 200
    assert "access_token" in resp.cookies
    assert "refresh_token" in resp.cookies
    mock_session_svc.refresh.assert_called_once()


def test_refresh_without_cookie_returns_401(client):
    resp = client.post("/api/auth/refresh")
    assert resp.status_code == 401


def test_refresh_401_drops_the_dead_cookies(client, mock_session_svc):
    """Отказ обязан унести с собой куку, из-за которой он случился.

    Иначе отказ ничего не заканчивает: вкладка приходит с той же мёртвой парой
    на каждый опрос и на каждое открытие формы входа, а сервер каждый раз
    отвечает ей отзывом. Так свежий вход умирал через несколько секунд после
    того, как человек его сделал.
    """
    mock_session_svc.refresh = AsyncMock(
        side_effect=HTTPException(
            status_code=401, detail="Недействительный refresh-токен"
        )
    )

    resp = client.post("/api/auth/refresh", cookies={"refresh_token": "revoked"})

    assert resp.status_code == 401
    dropped = resp.headers.get_list("set-cookie")
    assert any(c.startswith("access_token=") and "Max-Age=0" in c for c in dropped)
    assert any(
        c.startswith("refresh_token=") and "Max-Age=0" in c and "Path=/api/auth" in c
        for c in dropped
    )


def test_web_session_redirects_anonymous_user_to_login(client):
    """Гостя уводит на вход — вместе с тем, куда он шёл.

    Без `next` вход выглядит как «ничего не произошло»: человек логинится и
    попадает на дефолтную страницу своей роли, а не туда, откуда его увели, —
    и открыть адрес заново обычно не догадывается.
    """
    resp = client.get(
        "/api/auth/web-session",
        params={"next": "/admin/dashboard"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/login?next=%2Fadmin%2Fdashboard"


def test_web_session_sends_guest_to_anon_target_instead_of_login(client):
    """Запуск установленного приложения гостем — не повод показывать вход.

    Сюда приходят с /pwa/launch: у ярлыка на домашнем экране нет страницы, с
    которой человека увели, и «сессии нет» там значит просто «гость». Форма
    входа при каждом запуске — ровно то, от чего этот параметр и заводился.
    """
    resp = client.get(
        "/api/auth/web-session",
        params={"next": "/pwa/launch?r=1", "anon": "/"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/"


def test_web_session_anon_target_rejects_external_origin(client):
    """`anon` проверяется так же, как `next`: чужой origin — готовый фишинг."""
    resp = client.get(
        "/api/auth/web-session",
        params={"next": "/pwa/launch", "anon": "https://evil.example/"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/"


def test_web_session_dead_session_uses_anon_target(client, mock_session_svc):
    """Отозванная сессия при запуске приложения тоже ведёт на главную.

    Куки при этом снимаются: держать мёртвую пару незачем.
    """
    mock_session_svc.refresh = AsyncMock(
        side_effect=HTTPException(status_code=401, detail="Недействительный refresh-токен")
    )

    resp = client.get(
        "/api/auth/web-session",
        params={"next": "/pwa/launch?r=1", "anon": "/"},
        cookies={"refresh_token": "revoked"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/"


def test_web_session_login_redirect_drops_external_return_url(client):
    """Чужой origin не доезжает до формы входа даже параметром.

    Иначе редирект после входа становится готовым фишинговым переходом: пароль
    человек вводит у нас, а оказывается на чужом сайте.
    """
    resp = client.get(
        "/api/auth/web-session",
        params={"next": "https://evil.example/admin"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"


def test_web_session_refreshes_and_returns_to_protected_page(client, mock_session_svc):
    resp = client.get(
        "/api/auth/web-session",
        params={"next": "/expert/portfolio?tab=drafts"},
        cookies={"refresh_token": "old_ref_token"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/expert/portfolio?tab=drafts"
    assert "access_token" in resp.cookies
    assert "refresh_token" in resp.cookies
    mock_session_svc.refresh.assert_awaited_once()


@pytest.mark.parametrize(
    "next_url",
    ["//evil.example", "/\\evil.example", "https://evil.example/admin"],
)
def test_web_session_rejects_external_return_url(client, mock_session_svc, next_url):
    resp = client.get(
        "/api/auth/web-session",
        params={"next": next_url},
        cookies={"refresh_token": "old_ref_token"},
        follow_redirects=False,
    )

    assert resp.status_code == 303
    assert resp.headers["location"] == "/"


def test_logout_calls_revoke(client, mock_session_svc):

    async def mock_current_user(request=None):
        return {"user_id": 1, "username": "u", "user_type": "specialist", "id": 1}

    app.dependency_overrides[get_current_user] = mock_current_user

    resp = client.post(
        "/api/auth/logout",
        cookies={"access_token": "acc_token_abc", "refresh_token": "ref_token_xyz"},
    )
    assert resp.status_code == 200
    mock_session_svc.revoke_session.assert_called_once()

    del app.dependency_overrides[get_current_user]
