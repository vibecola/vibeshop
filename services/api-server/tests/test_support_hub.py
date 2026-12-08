"""Разбор конвертов шины и поведение реестра соединений."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.realtime.support_hub import (
    WS_CLOSE_BUS_DOWN,
    WS_CLOSE_SLOW_CONSUMER,
    Connection,
    SupportHub,
)


def _conn(user_id, *, is_admin=False):
    websocket = MagicMock()
    websocket.close = AsyncMock()
    return Connection(websocket, user_id=user_id, is_admin=is_admin)


def _drain(conn):
    out = []
    while not conn.queue.empty():
        out.append(conn.queue.get_nowait())
    return out


def _envelope(**over):
    envelope = {
        "event": "message.created",
        "ticket_id": 41,
        "to": {"user_id": 108, "admins": True},
        "unread_for": None,
        "author_id": 24,
        "data": {"message": {"id": 9, "author_id": 24, "is_mine": False}},
    }
    envelope.update(over)
    return envelope


@pytest.mark.asyncio
async def test_dispatch_reaches_owner_and_admins():
    hub = SupportHub()
    owner, admin, stranger = _conn(108), _conn(24, is_admin=True), _conn(777)
    for c in (owner, admin, stranger):
        assert hub.register(c) is True

    await hub.dispatch(_envelope())

    assert len(_drain(owner)) == 1
    assert len(_drain(admin)) == 1
    # Посторонний не подписан ни на тикет, ни на очередь.
    assert _drain(stranger) == []


@pytest.mark.asyncio
async def test_is_mine_is_computed_per_recipient():
    # Флаг зависит от того, кто смотрит, поэтому отправитель его не знает и
    # проставляется он здесь.
    hub = SupportHub()
    author, other = _conn(24, is_admin=True), _conn(108)
    hub.register(author)
    hub.register(other)

    await hub.dispatch(_envelope())

    assert _drain(author)[0]["data"]["message"]["is_mine"] is True
    assert _drain(other)[0]["data"]["message"]["is_mine"] is False


@pytest.mark.asyncio
async def test_deleted_author_is_nobodys_message():
    # У сообщений удалённых авторов author_id null; подставленный ноль сделал
    # бы их «своими» для служебного вызова, у которого id тоже ноль.
    hub = SupportHub()
    machine = _conn(0, is_admin=True)
    hub.register(machine)

    await hub.dispatch(_envelope(author_id=None))

    assert _drain(machine)[0]["data"]["message"]["is_mine"] is False


@pytest.mark.asyncio
async def test_ticket_created_goes_to_admins_only():
    hub = SupportHub()
    owner, admin = _conn(108), _conn(24, is_admin=True)
    hub.register(owner)
    hub.register(admin)

    await hub.dispatch(
        _envelope(
            event="ticket.created",
            to={"user_id": None, "admins": True},
            data={"id": 41},
        )
    )

    assert _drain(owner) == []
    assert len(_drain(admin)) == 1


@pytest.mark.asyncio
async def test_unread_is_pushed_to_everyone_when_target_is_all():
    hub = SupportHub(pool=MagicMock())
    owner, admin = _conn(108), _conn(24, is_admin=True)
    hub.register(owner)
    hub.register(admin)

    repo = MagicMock()
    repo.user_unread_total = AsyncMock(return_value=2)
    repo.admin_unread_total = AsyncMock(
        return_value={"count": 5, "new_tickets": 1, "unread_messages": 5}
    )
    with patch("app.realtime.support_hub.SupportRepository", return_value=repo):
        await hub.dispatch(_envelope(unread_for="all"))

    owner_events = _drain(owner)
    admin_events = _drain(admin)
    assert owner_events[-1] == {
        "event": "unread.changed", "ticket_id": None, "data": {"count": 2},
    }
    # Администратору едет его собственный счётчик с разбивкой.
    assert admin_events[-1]["data"]["new_tickets"] == 1


@pytest.mark.asyncio
async def test_unread_targeted_at_one_person_skips_others():
    # Прочтение меняет бейдж только у прочитавшего: остальные лишь узнали, что
    # их сообщение увидели.
    hub = SupportHub(pool=MagicMock())
    reader, other = _conn(108), _conn(24, is_admin=True)
    hub.register(reader)
    hub.register(other)

    repo = MagicMock()
    repo.user_unread_total = AsyncMock(return_value=0)
    repo.admin_unread_total = AsyncMock(return_value={"count": 9})
    with patch("app.realtime.support_hub.SupportRepository", return_value=repo):
        await hub.dispatch(
            _envelope(
                event="ticket.read",
                unread_for=108,
                data={"reader": "user", "last_read_id": 9},
            )
        )

    assert any(e["event"] == "unread.changed" for e in _drain(reader))
    assert all(e["event"] != "unread.changed" for e in _drain(other))


@pytest.mark.asyncio
async def test_slow_consumer_is_closed_not_buffered():
    hub = SupportHub()
    slow = _conn(108)
    hub.register(slow)
    while not slow.queue.full():
        slow.queue.put_nowait({"filler": True})

    await hub.dispatch(_envelope())

    slow.websocket.close.assert_awaited_once_with(code=WS_CLOSE_SLOW_CONSUMER)
    # И выписан из реестра, чтобы не получать следующие события.
    assert hub.connection_count() == 0


@pytest.mark.asyncio
async def test_connection_limit_per_user():
    hub = SupportHub()
    with patch("app.realtime.support_hub.settings.SUPPORT_WS_MAX_PER_USER", 2):
        assert hub.register(_conn(108)) is True
        assert hub.register(_conn(108)) is True
        assert hub.register(_conn(108)) is False
    # Лимит на человека, а не общий.
    assert hub.register(_conn(999)) is True


@pytest.mark.asyncio
async def test_stop_closes_every_connection_with_restart_code():
    # Соединение, по которому уже ничего не придёт, хуже закрытого: клиент
    # считает, что всё в порядке, и не включает резервный опрос.
    hub = SupportHub()
    conns = [_conn(1), _conn(2, is_admin=True)]
    for c in conns:
        hub.register(c)

    await hub.stop()

    for c in conns:
        c.websocket.close.assert_awaited_once_with(code=WS_CLOSE_BUS_DOWN)
    assert hub.connection_count() == 0


@pytest.mark.asyncio
async def test_garbage_on_the_bus_is_ignored():
    hub = SupportHub()
    conn = _conn(108)
    hub.register(conn)

    await hub._on_bus_message({"data": "не json"})

    assert _drain(conn) == []
