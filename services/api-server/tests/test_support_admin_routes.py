# tests/test_support_admin_routes.py
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.routers import admin_support


def _app(service, role="admin"):
    app = FastAPI()
    app.include_router(admin_support.router, prefix="/api")
    app.dependency_overrides[admin_support.get_support_service] = lambda: service
    app.dependency_overrides[admin_support.security.get_current_user] = lambda: {"id": 9, "user_type": role}
    return app


@pytest.mark.asyncio
async def test_claim_returns_409_on_conflict():
    service = MagicMock()
    service.claim = AsyncMock(side_effect=HTTPException(status_code=409, detail="занят"))
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/admin/support/tickets/1/claim")
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_revisions_endpoint_exists():
    service = MagicMock()
    service.get_revisions = AsyncMock(return_value=[])
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/messages/5/revisions")
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_list_tickets_forwards_filter_mine():
    service = MagicMock()
    service.list_admin_tickets = AsyncMock(return_value=[])
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets?filter=mine")
    assert r.status_code == 200
    assert service.list_admin_tickets.await_args.kwargs["ticket_filter"] == "mine"


@pytest.mark.asyncio
async def test_list_tickets_filter_defaults_to_new():
    service = MagicMock()
    service.list_admin_tickets = AsyncMock(return_value=[])
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets")
    assert r.status_code == 200
    assert service.list_admin_tickets.await_args.kwargs["ticket_filter"] == "new"


@pytest.mark.asyncio
async def test_list_tickets_filter_all_explicit():
    service = MagicMock()
    service.list_admin_tickets = AsyncMock(return_value=[])
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets?filter=all")
    assert r.status_code == 200
    assert service.list_admin_tickets.await_args.kwargs["ticket_filter"] == "all"


@pytest.mark.asyncio
async def test_list_tickets_invalid_filter_rejected():
    service = MagicMock()
    service.list_admin_tickets = AsyncMock(return_value=[])
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets?filter=bogus")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_assign_forwards_target_admin_id():
    service = MagicMock()
    service.assign = AsyncMock(
        return_value={
            "id": 1,
            "title": "T",
            "status": "in_progress",
            "assigned_to": 12,
            "created_at": "2026-06-14T00:00:00",
            "messages": [],
        }
    )
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/admin/support/tickets/1/assign", json={"admin_id": 12})
    assert r.status_code == 200
    assert service.assign.await_args.kwargs["target_admin_id"] == 12
    assert service.assign.await_args.kwargs["ticket_id"] == 1


@pytest.mark.asyncio
async def test_claim_success_returns_ticket_detail():
    service = MagicMock()
    service.claim = AsyncMock(
        return_value={
            "id": 1,
            "title": "T",
            "status": "in_progress",
            "assigned_to": 9,
            "created_at": "2026-06-14T00:00:00",
            "messages": [],
        }
    )
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/admin/support/tickets/1/claim")
    assert r.status_code == 200
    data = r.json()
    assert data["id"] == 1
    assert data["status"] == "in_progress"
    assert data["assigned_to"] == 9


@pytest.mark.asyncio
async def test_get_ticket_returns_detail():
    service = MagicMock()
    service.get_admin_ticket = AsyncMock(
        return_value={
            "id": 7,
            "title": "T",
            "status": "new",
            "assigned_to": None,
            "created_at": "2026-06-14T00:00:00",
            "messages": [],
        }
    )
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets/7")
    assert r.status_code == 200
    assert service.get_admin_ticket.await_args.kwargs["ticket_id"] == 7


@pytest.mark.asyncio
async def test_poll_messages_forwards_since():
    service = MagicMock()
    service.poll_admin_messages = AsyncMock(return_value=[])
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets/3/messages?since=42")
    assert r.status_code == 200
    assert service.poll_admin_messages.await_args.kwargs["since_id"] == 42
    assert service.poll_admin_messages.await_args.kwargs["ticket_id"] == 3


@pytest.mark.asyncio
async def test_update_note_returns_204():
    service = MagicMock()
    service.update_note = AsyncMock(return_value=None)
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.put("/api/admin/support/tickets/1/note", json={"note": "x"})
    assert r.status_code == 204
    assert r.content == b""
    service.update_note.assert_awaited_once()
    assert service.update_note.await_args.kwargs["ticket_id"] == 1


@pytest.mark.asyncio
async def test_post_message_returns_201():
    service = MagicMock()
    service.post_admin_message = AsyncMock(
        return_value={
            "id": 5,
            "author_role": "admin",
            "author_id": 9,
            "body": "hi",
            "is_mine": True,
            "is_edited": False,
            "is_deleted": False,
            "created_at": "2026-06-14T00:00:00",
            "media": [],
        }
    )
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/admin/support/tickets/1/messages", json={"body": "hi"})
    assert r.status_code == 201
    assert service.post_admin_message.await_args.kwargs["ticket_id"] == 1


@pytest.mark.asyncio
async def test_close_ticket_returns_204():
    service = MagicMock()
    service.admin_close_ticket = AsyncMock(return_value=None)
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/admin/support/tickets/1/close")
    assert r.status_code == 204
    assert r.content == b""
    assert service.admin_close_ticket.await_args.kwargs["ticket_id"] == 1


@pytest.mark.asyncio
async def test_unread_count_returns_count_with_breakdown():
    service = MagicMock()
    service.admin_unread = AsyncMock(
        return_value={"count": 4, "new_tickets": 1, "unread_messages": 4}
    )
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/unread-count")
    assert r.status_code == 200
    # `count` остаётся на месте ради старого фронта, разбивка едет рядом.
    assert r.json() == {"count": 4, "new_tickets": 1, "unread_messages": 4}


@pytest.mark.asyncio
async def test_mark_read_forwards_last_message_id():
    service = MagicMock()
    service.mark_admin_read = AsyncMock(return_value=7)
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post(
            "/api/admin/support/tickets/1/read", json={"last_message_id": 42}
        )
    assert r.status_code == 200
    # Возвращается записанная позиция, а не запрошенная: сервер зажимает её по
    # максимальному существующему id.
    assert r.json() == {"last_read_id": 7}
    service.mark_admin_read.assert_awaited_once()
    assert service.mark_admin_read.await_args.kwargs["last_message_id"] == 42


@pytest.mark.asyncio
async def test_get_ticket_forwards_mark_read_flag():
    service = MagicMock()
    service.get_admin_ticket = AsyncMock(return_value={
        "id": 1, "title": "T", "status": "new", "created_at": "2026-06-14T00:00:00",
        "messages": [], "author_id": 7, "author_name": "X", "author_kind": "user",
        "internal_note": "",
    })
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/admin/support/tickets/1?mark_read=false")
    assert r.status_code == 200
    assert service.get_admin_ticket.await_args.kwargs["mark_read"] is False


@pytest.mark.asyncio
async def test_post_message_propagates_403():
    service = MagicMock()
    service.post_admin_message = AsyncMock(
        side_effect=HTTPException(status_code=403, detail="не назначен")
    )
    app = _app(service)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/admin/support/tickets/1/messages", json={"body": "hi"})
    assert r.status_code == 403
