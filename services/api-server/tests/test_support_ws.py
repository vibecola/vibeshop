"""Рукопожатие, авторизация и входящие кадры WebSocket поддержки."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.realtime.support_hub import SupportHub
from app.routers import support_ws
from app.utils import security

_SESSION = json.dumps({"id": 108, "username": "u", "user_type": "company"})
_ADMIN_SESSION = json.dumps({"id": 24, "username": "a", "user_type": "admin"})


def _app(*, session=_SESSION, hub=None, events=None, pool=None):
    app = FastAPI()
    app.include_router(support_ws.router, prefix="/api")
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=session)
    app.state.redis = redis
    app.state.pool = pool
    app.state.support_hub = hub if hub is not None else SupportHub()
    app.state.support_events = events
    return app


# В тестах ENV=dev, поэтому берём origin из dev-списка CORS: так проверка
# идёт против настоящих настроек, а не против подменённых.
_ALLOWED_ORIGIN = "http://localhost:3000"


def _client(app, *, token="tok", origin=_ALLOWED_ORIGIN):
    client = TestClient(app)
    if token:
        client.cookies.set("access_token", token)
    client.headers.update({"Origin": origin} if origin else {})
    return client


def _expect_close(client, path="/api/support/ws"):
    with client.websocket_connect(path) as ws, pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    return exc.value.code


def test_missing_session_closes_4401():
    # accept-then-close намеренно: отказ без рукопожатия браузер показывает как
    # безликую сетевую ошибку, и клиент не отличит «разлогинен» от «нет связи».
    client = _client(_app(session=None))
    assert _expect_close(client) == support_ws.WS_CLOSE_UNAUTHORIZED


def test_no_cookie_closes_4401():
    client = _client(_app(), token=None)
    assert _expect_close(client) == support_ws.WS_CLOSE_UNAUTHORIZED


def test_foreign_origin_closes_4403():
    # CORS на WebSocket не действует: чужая страница открыла бы сокет от имени
    # залогиненного человека вместе с его кукой.
    client = _client(_app(), origin="https://evil.example")
    assert _expect_close(client) == support_ws.WS_CLOSE_FORBIDDEN_ORIGIN


def test_allowed_origin_connects():
    client = _client(_app())
    with client.websocket_connect("/api/support/ws") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["event"] == "pong"


def test_absent_origin_is_allowed():
    # Пустой Origin — это не браузер: кука туда сама не попадёт, а без сессии
    # соединение всё равно закроется.
    client = _client(_app(), origin=None)
    with client.websocket_connect("/api/support/ws") as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["event"] == "pong"


def test_connection_limit_closes_4429():
    hub = MagicMock()
    hub.register = MagicMock(return_value=False)
    hub.unregister = MagicMock()
    client = _client(_app(hub=hub))
    assert _expect_close(client) == support_ws.WS_CLOSE_TOO_MANY


def test_hub_not_started_closes_instead_of_500():
    app = _app()
    app.state.support_hub = None
    client = _client(app)
    assert _expect_close(client) == support_ws.WS_CLOSE_UNAUTHORIZED


def test_unknown_frame_is_ignored_not_fatal():
    client = _client(_app())
    with client.websocket_connect("/api/support/ws") as ws:
        ws.send_json({"type": "send_message", "body": "через сокет нельзя"})
        ws.send_text("не json")
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["event"] == "pong"


def test_typing_reaches_the_other_side():
    pool = MagicMock()
    events = MagicMock()
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 41, "user_id": 108})
    with patch("app.routers.support_ws.SupportRepository", return_value=repo):
        client = _client(_app(events=events, pool=pool))
        with client.websocket_connect("/api/support/ws") as ws:
            ws.send_json({"type": "typing", "ticket_id": 41})
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["event"] == "pong"
    events.typing.assert_called_once_with(ticket_id=41, ticket_user_id=108, role="user")


def test_typing_on_foreign_ticket_is_dropped():
    pool = MagicMock()
    events = MagicMock()
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 41, "user_id": 999})
    with patch("app.routers.support_ws.SupportRepository", return_value=repo):
        client = _client(_app(events=events, pool=pool))
        with client.websocket_connect("/api/support/ws") as ws:
            ws.send_json({"type": "typing", "ticket_id": 41})
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["event"] == "pong"
    events.typing.assert_not_called()


def test_admin_may_type_in_any_ticket():
    pool = MagicMock()
    events = MagicMock()
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 41, "user_id": 999})
    with patch("app.routers.support_ws.SupportRepository", return_value=repo):
        client = _client(_app(session=_ADMIN_SESSION, events=events, pool=pool))
        with client.websocket_connect("/api/support/ws") as ws:
            ws.send_json({"type": "typing", "ticket_id": 41})
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["event"] == "pong"
    events.typing.assert_called_once_with(ticket_id=41, ticket_user_id=999, role="admin")


def test_typing_is_throttled():
    pool = MagicMock()
    events = MagicMock()
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 41, "user_id": 108})
    with patch("app.routers.support_ws.SupportRepository", return_value=repo):
        client = _client(_app(events=events, pool=pool))
        with client.websocket_connect("/api/support/ws") as ws:
            for _ in range(5):
                ws.send_json({"type": "typing", "ticket_id": 41})
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["event"] == "pong"
    assert events.typing.call_count == 1


def test_session_lookup_uses_the_same_key_as_http_auth():
    app = _app()
    client = _client(app, token="abc")
    with client.websocket_connect("/api/support/ws") as ws:
        ws.send_json({"type": "ping"})
        ws.receive_json()
    app.state.redis.get.assert_awaited_with(security.session_key("abc"))


@pytest.mark.asyncio
async def test_hub_fans_out_to_user_ids():
    from app.realtime.support_hub import Connection

    hub = SupportHub()
    conns = {}
    for uid in (1, 2, 3):
        ws = MagicMock()
        ws.close = AsyncMock()
        conns[uid] = Connection(ws, user_id=uid, is_admin=False)
        assert hub.register(conns[uid]) is True

    await hub.dispatch({
        "event": "procurement.request.new",
        "ticket_id": None,
        "to": {"user_ids": [1, 2]},
        "unread_for": None,
        "author_id": None,
        "data": {"request_id": 7},
    })

    for uid in (1, 2):
        assert conns[uid].queue.get_nowait() == {
            "event": "procurement.request.new", "ticket_id": None, "data": {"request_id": 7},
        }
    assert conns[3].queue.empty()
