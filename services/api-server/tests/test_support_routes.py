from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.routers import support


def _client_app(service, user=None):
    app = FastAPI()
    app.include_router(support.router, prefix="/api")
    app.dependency_overrides[support.get_support_service] = lambda: service
    app.dependency_overrides[support.security.get_current_user] = lambda: user or {"id": 7, "user_type": "specialist"}
    return app


@pytest.mark.asyncio
async def test_create_ticket_returns_201():
    service = MagicMock()
    service.create_ticket = AsyncMock(return_value={
        "id": 1, "title": "T", "status": "new",
        "assigned_to": None, "created_at": "2026-06-14T00:00:00", "messages": [],
    })
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/support/tickets", json={"title": "T", "body": "проблема", "image_urls": []})
    assert r.status_code == 201


@pytest.mark.asyncio
async def test_get_foreign_ticket_propagates_403():
    service = MagicMock()
    service.get_user_ticket = AsyncMock(side_effect=HTTPException(status_code=403, detail="Нет доступа"))
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/tickets/1")
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_unread_count_shape():
    service = MagicMock()
    service.user_unread = AsyncMock(return_value=3)
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/unread-count")
    assert r.status_code == 200
    assert r.json() == {"count": 3}


@pytest.mark.asyncio
async def test_list_tickets_closed_passes_status_filter():
    service = MagicMock()
    service.list_user_tickets = AsyncMock(return_value=[])
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/tickets?status=closed")
    assert r.status_code == 200
    assert service.list_user_tickets.await_args.kwargs["status_filter"] == "closed"


@pytest.mark.asyncio
async def test_list_tickets_defaults_to_active():
    service = MagicMock()
    service.list_user_tickets = AsyncMock(return_value=[])
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/tickets")
    assert r.status_code == 200
    assert service.list_user_tickets.await_args.kwargs["status_filter"] == "active"


@pytest.mark.asyncio
async def test_post_message_returns_201_and_forwards_message_create():
    from app.models.support import MessageCreate

    service = MagicMock()
    service.post_user_message = AsyncMock(return_value={
        "id": 5, "author_role": "user", "author_id": 7, "body": "привет",
        "is_mine": True, "is_edited": False, "is_deleted": False,
        "created_at": "2026-06-14T00:00:00", "media": [],
    })
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/support/tickets/3/messages", json={"body": "привет", "image_urls": []})
    assert r.status_code == 201
    kwargs = service.post_user_message.await_args.kwargs
    assert kwargs["ticket_id"] == 3
    assert isinstance(kwargs["body_model"], MessageCreate)
    assert kwargs["body_model"].body == "привет"


@pytest.mark.asyncio
async def test_delete_message_returns_204():
    service = MagicMock()
    service.delete_message = AsyncMock(return_value=None)
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.delete("/api/support/messages/9")
    assert r.status_code == 204
    assert r.content == b""
    assert service.delete_message.await_args.kwargs["message_id"] == 9


@pytest.mark.asyncio
async def test_edit_message_forwards_message_edit():
    from app.models.support import MessageEdit

    service = MagicMock()
    service.edit_message = AsyncMock(return_value={
        "id": 5, "author_role": "user", "author_id": 7, "body": "новый текст",
        "is_mine": True, "is_edited": True, "is_deleted": False,
        "created_at": "2026-06-14T00:00:00", "media": [],
    })
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.patch("/api/support/messages/5", json={"body": "новый текст"})
    assert r.status_code == 200
    kwargs = service.edit_message.await_args.kwargs
    assert kwargs["message_id"] == 5
    assert isinstance(kwargs["body_model"], MessageEdit)


@pytest.mark.asyncio
async def test_poll_messages_passes_since():
    service = MagicMock()
    service.poll_user_messages = AsyncMock(return_value=[])
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/tickets/2/messages?since=42")
    assert r.status_code == 200
    kwargs = service.poll_user_messages.await_args.kwargs
    assert kwargs["ticket_id"] == 2
    assert kwargs["since_id"] == 42


@pytest.mark.asyncio
async def test_close_ticket_returns_204():
    service = MagicMock()
    service.close_ticket = AsyncMock(return_value=None)
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/support/tickets/4/close")
    assert r.status_code == 204
    assert r.content == b""
    assert service.close_ticket.await_args.kwargs["ticket_id"] == 4


@pytest.mark.asyncio
async def test_upload_image_png_returns_url(monkeypatch):
    service = MagicMock()
    mock_upload = AsyncMock(return_value={
        "public_url": "https://x/y.png",
        "variants": {"thumbnail": "https://x/y_thumb.png"},
    })
    monkeypatch.setattr(support, "upload_image_stream", mock_upload)
    app = _client_app(service)
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"0" * 16
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post(
            "/api/support/images",
            files={"file": ("x.png", png_bytes, "image/png")},
        )
    assert r.status_code == 200
    assert r.json() == {
        "url": "https://x/y.png",
        "thumbnail_url": "https://x/y_thumb.png",
    }
    assert mock_upload.await_args.kwargs["bucket"] == "support"
    assert mock_upload.await_args.kwargs["generate_thumbnail"] is True
    # Лимит уезжает В загрузчик, а не проверяется здесь после чтения: в этом и
    # была правка. Файл передаётся объектом — читает его потоком сам загрузчик.
    assert mock_upload.await_args.kwargs["max_size"] == 20 * 1024 * 1024
    assert hasattr(mock_upload.await_args.kwargs["file"], "read")


@pytest.mark.asyncio
async def test_upload_image_rejects_pdf(monkeypatch):
    service = MagicMock()
    mock_upload = AsyncMock()
    monkeypatch.setattr(support, "upload_image_stream", mock_upload)
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post(
            "/api/support/images",
            files={"file": ("x.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
    assert r.status_code == 400
    # Тип отбит до загрузчика: до S3 такой файл не доезжает вовсе.
    mock_upload.assert_not_awaited()


@pytest.mark.asyncio
async def test_mark_read_returns_recorded_position():
    service = MagicMock()
    service.mark_user_read = AsyncMock(return_value=9)
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/support/tickets/1/read", json={"last_message_id": 12})
    assert r.status_code == 200
    assert r.json() == {"last_read_id": 9}
    assert service.mark_user_read.await_args.kwargs["last_message_id"] == 12


@pytest.mark.asyncio
async def test_mark_read_rejects_negative_position():
    service = MagicMock()
    service.mark_user_read = AsyncMock(return_value=0)
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/support/tickets/1/read", json={"last_message_id": -1})
    assert r.status_code == 422
    service.mark_user_read.assert_not_awaited()


@pytest.mark.asyncio
async def test_mark_read_propagates_403():
    service = MagicMock()
    service.mark_user_read = AsyncMock(
        side_effect=HTTPException(status_code=403, detail="Нет доступа")
    )
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/support/tickets/1/read", json={"last_message_id": 3})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_get_ticket_defaults_to_marking_read():
    # Старый фронт про флаг не знает и должен продолжать работать как раньше.
    service = MagicMock()
    service.get_user_ticket = AsyncMock(return_value={
        "id": 1, "title": "T", "status": "new", "assigned_to": None,
        "created_at": "2026-06-14T00:00:00", "messages": [],
    })
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/tickets/1")
    assert r.status_code == 200
    assert service.get_user_ticket.await_args.kwargs["mark_read"] is True


@pytest.mark.asyncio
async def test_poll_messages_forwards_mark_read_false():
    service = MagicMock()
    service.poll_user_messages = AsyncMock(return_value=[])
    app = _client_app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/support/tickets/1/messages?since=5&mark_read=false")
    assert r.status_code == 200
    kwargs = service.poll_user_messages.await_args.kwargs
    assert kwargs["since_id"] == 5
    assert kwargs["mark_read"] is False
