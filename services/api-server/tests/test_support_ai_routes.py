from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.routers import admin_support


def _app(service, role="admin"):
    app = FastAPI()
    app.include_router(admin_support.router, prefix="/api")
    app.dependency_overrides[admin_support.get_support_ai_service] = lambda: service
    app.dependency_overrides[admin_support.security.get_current_user] = lambda: {
        "id": 9,
        "user_type": role,
    }
    return app


@pytest.mark.asyncio
async def test_summary_returns_text():
    service = MagicMock()
    service.summarize = AsyncMock(return_value="Проблема: письмо\nСейчас: ждём логи")
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/tickets/5/ai-summary")
    assert r.status_code == 200
    assert r.json() == {"summary": "Проблема: письмо\nСейчас: ждём логи"}
    assert service.summarize.await_args.kwargs["ticket_id"] == 5


@pytest.mark.asyncio
async def test_summary_forwards_404():
    service = MagicMock()
    service.summarize = AsyncMock(side_effect=HTTPException(status_code=404, detail="нет"))
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/tickets/777/ai-summary")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_summary_forwards_503():
    service = MagicMock()
    service.summarize = AsyncMock(
        side_effect=HTTPException(status_code=503, detail="ИИ сейчас недоступен. Попробуйте ещё раз.")
    )
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/tickets/5/ai-summary")
    assert r.status_code == 503
    assert r.json()["detail"] == "ИИ сейчас недоступен. Попробуйте ещё раз."


@pytest.mark.asyncio
async def test_rewrite_returns_text():
    service = MagicMock()
    service.rewrite = AsyncMock(return_value="Добрый день. Проверяем обращение.")
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/ai/rewrite", json={"text": "щас гляну"})
    assert r.status_code == 200
    assert r.json() == {"text": "Добрый день. Проверяем обращение."}
    assert service.rewrite.await_args.kwargs["text"] == "щас гляну"


@pytest.mark.asyncio
async def test_rewrite_requires_text_field():
    service = MagicMock()
    service.rewrite = AsyncMock(return_value="x")
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/ai/rewrite", json={})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_rewrite_forwards_400():
    service = MagicMock()
    service.rewrite = AsyncMock(side_effect=HTTPException(status_code=400, detail="пусто"))
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/ai/rewrite", json={"text": "  "})
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_rewrite_path_is_not_eaten_by_ticket_route():
    """`/ai/rewrite` не должен попасть в `/tickets/{id}` — префиксы разные."""
    service = MagicMock()
    service.rewrite = AsyncMock(return_value="ок")
    async with AsyncClient(
        transport=ASGITransport(app=_app(service)), base_url="http://test"
    ) as c:
        r = await c.post("/api/admin/support/ai/rewrite", json={"text": "текст"})
    assert r.status_code == 200
    assert service.rewrite.called
