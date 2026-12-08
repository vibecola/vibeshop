"""X-Service-Token не работает из интернета (NEC-577).

Токен открывает всё админское API без сессии и капчи, поэтому угнанный файл
не должен срабатывать через nginx. Пускается только прямой вызов api-server —
на проде это ssh-туннель на 127.0.0.1:8000 хоста.
"""
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis

_SERVICE_TOKEN = "svc-token-for-tests"
_NGINX_DIR = Path(__file__).resolve().parents[2] / "nginx"


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_redis] = lambda: MagicMock()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _put_attributes(client, headers: dict):
    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        return client.put("/api/categories/171/attributes", json={"attributes": []}, headers=headers)


@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_direct_call_accepts_service_token(mock_set, client):
    response = _put_attributes(client, {"X-Service-Token": _SERVICE_TOKEN})

    assert response.status_code == 204
    mock_set.assert_awaited_once()


@pytest.mark.parametrize(
    "proxy_header",
    [
        {"X-Forwarded-For": "203.0.113.7"},
        {"X-Real-IP": "203.0.113.7"},
        {"X-Forwarded-Proto": "https"},
    ],
)
@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_proxied_call_refuses_correct_service_token(mock_set, client, proxy_header):
    response = _put_attributes(client, {"X-Service-Token": _SERVICE_TOKEN, **proxy_header})

    assert response.status_code == 403
    assert "ssh-туннель" in response.json()["detail"]
    mock_set.assert_not_called()


@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_proxied_wrong_token_gives_same_answer(mock_set, client):
    """Снаружи нельзя отличить верный токен от неверного: ответ один и тот же."""
    right = _put_attributes(client, {"X-Service-Token": _SERVICE_TOKEN, "X-Forwarded-For": "203.0.113.7"})
    wrong = _put_attributes(client, {"X-Service-Token": "not-the-token", "X-Forwarded-For": "203.0.113.7"})

    assert right.status_code == wrong.status_code == 403
    assert right.json() == wrong.json()
    mock_set.assert_not_called()


def _server_block(conf: str, server_name: str, listen: str) -> str:
    """Текст server-блока с данным server_name и listen (без вложенного разбора)."""
    for match in re.finditer(r"^server \{\n(.*?)^\}", conf, re.S | re.M):
        body = match.group(1)
        if re.search(rf"^\s+server_name {re.escape(server_name)};", body, re.M) and f"listen {listen}" in body:
            return body
    raise AssertionError(f"server-блок {server_name} ({listen}) не найден")


@pytest.mark.parametrize(
    ("conf_name", "server_name", "listen"),
    [("default.conf", "erablaga.ru", "443 ssl"), ("dev.conf", "localhost", "80")],
)
def test_nginx_refuses_service_token_at_server_level(conf_name, server_name, listen):
    """Отказ стоит на уровне server: новый location к api-server его не обходит."""
    conf = (_NGINX_DIR / conf_name).read_text(encoding="utf-8")
    block = _server_block(conf, server_name, listen)

    guard = re.search(r"^    if \(\$http_x_service_token\) \{\n\s+return 403;\n    \}", block, re.M)
    assert guard, f"{conf_name}: в server {server_name} нет отказа на X-Service-Token"
