"""Второй рубеж доступа к разделу «Платежи».

Раздел показывает чужие деньги, поэтому проверяем именно отказы: без токена и
с чужим токеном ручки обязаны молчать, а перебор пина — упираться в блокировку.
"""
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app
from app.routers.admin_payments import get_admin_payments_service
from app.services.admin_payments import AdminPaymentsService
from app.utils import security
from app.utils.admin_auth import require_admin

ADMIN = {"id": 7, "user_type": "admin"}
PIN = "481596"


class FakeRedis:
    """Минимальный Redis: строки + TTL, без времени — тестам его хватает."""

    def __init__(self):
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value
        if ex:
            self.ttls[key] = ex

    async def delete(self, *keys):
        for key in keys:
            self.store.pop(key, None)
            self.ttls.pop(key, None)

    async def incr(self, key):
        value = int(self.store.get(key, 0)) + 1
        self.store[key] = str(value)
        return value

    async def expire(self, key, seconds):
        self.ttls[key] = seconds

    async def ttl(self, key):
        return self.ttls.get(key, -2)


@pytest.fixture
def api(monkeypatch):
    """Клиент с админом и подменённым Redis; сервис — настоящий, БД не трогаем."""
    redis = FakeRedis()
    app.state.redis = redis
    # Лимит по IP один на весь прогон и общий для тестов файла: проверяем здесь
    # блокировку по админу, а не slowapi.
    monkeypatch.setattr(app.state.limiter, "enabled", False)
    app.dependency_overrides[require_admin] = lambda: ADMIN
    # Пин-доступ живёт целиком в Redis и конфиге — репозитории ему не нужны,
    # поэтому сервис поднимаем без пула БД.
    app.dependency_overrides[get_admin_payments_service] = lambda: AdminPaymentsService(
        repo=None, payments_repo=None, clients={}
    )
    monkeypatch.setattr(settings, "PAYMENTS_ADMIN_PIN_HASH", security.hash_password(PIN))
    transport = ASGITransport(app=app)
    yield AsyncClient(transport=transport, base_url="http://test"), redis
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_unlock_with_correct_pin_issues_token(api):
    client, redis = api
    async with client as ac:
        resp = await ac.post("/api/admin/payments/unlock", json={"code": PIN})

    assert resp.status_code == 200
    token = resp.json()["token"]
    assert resp.json()["expires_in"] == settings.PAYMENTS_ADMIN_TOKEN_TTL_SECONDS
    # Токен привязан к админу, который его получил.
    assert redis.store[f"payments_admin:{token}"] == "7"


@pytest.mark.asyncio
async def test_unlock_with_wrong_pin_is_forbidden(api):
    client, _ = api
    async with client as ac:
        resp = await ac.post("/api/admin/payments/unlock", json={"code": "000000"})

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Неверный пин-код"


@pytest.mark.asyncio
async def test_unlock_locks_out_after_max_attempts(api):
    client, _ = api
    async with client as ac:
        for _ in range(settings.PAYMENTS_ADMIN_MAX_ATTEMPTS):
            await ac.post("/api/admin/payments/unlock", json={"code": "000000"})
        resp = await ac.post("/api/admin/payments/unlock", json={"code": "000000"})
        # Верный пин тоже не пускает: блокировка не обходится угадыванием.
        correct = await ac.post("/api/admin/payments/unlock", json={"code": PIN})

    assert resp.status_code == 429
    assert correct.status_code == 429


@pytest.mark.asyncio
async def test_unlock_is_unavailable_without_configured_hash(api, monkeypatch):
    client, _ = api
    monkeypatch.setattr(settings, "PAYMENTS_ADMIN_PIN_HASH", "")
    async with client as ac:
        resp = await ac.post("/api/admin/payments/unlock", json={"code": PIN})

    # Раздел закрыт, пока хеш не положили в секреты, — а не открыт для всех.
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_operations_require_section_token(api):
    client, _ = api
    app.dependency_overrides[get_admin_payments_service] = lambda: AsyncMock()
    async with client as ac:
        no_token = await ac.get("/api/admin/payments/operations")
        bad_token = await ac.get(
            "/api/admin/payments/operations",
            headers={"X-Payments-Token": "made-up-token"},
        )

    # 403, а не 401: сессия админа жива, не хватает доступа к разделу.
    assert no_token.status_code == 403
    assert bad_token.status_code == 403


@pytest.mark.asyncio
async def test_token_of_another_admin_is_rejected(api):
    client, redis = api
    app.dependency_overrides[get_admin_payments_service] = lambda: AsyncMock()
    redis.store["payments_admin:stolen"] = "999"   # токен другого админа
    redis.ttls["payments_admin:stolen"] = 1800
    async with client as ac:
        resp = await ac.get(
            "/api/admin/payments/operations",
            headers={"X-Payments-Token": "stolen"},
        )

    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_lock_revokes_token(api):
    client, redis = api
    async with client as ac:
        token = (await ac.post("/api/admin/payments/unlock", json={"code": PIN})).json()["token"]
        resp = await ac.post(
            "/api/admin/payments/lock", headers={"X-Payments-Token": token}
        )
        session = await ac.get(
            "/api/admin/payments/session", headers={"X-Payments-Token": token}
        )

    assert resp.status_code == 204
    assert f"payments_admin:{token}" not in redis.store
    # /session отвечает 200 и в закрытом состоянии — это не ошибка, а состояние.
    assert session.status_code == 200
    assert session.json()["unlocked"] is False
