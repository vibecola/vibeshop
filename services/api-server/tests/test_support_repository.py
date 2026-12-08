from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.support import SupportRepository


def _pool_with_conn(conn):
    pool = MagicMock()
    acquire_cm = MagicMock()
    acquire_cm.__aenter__ = AsyncMock(return_value=conn)
    acquire_cm.__aexit__ = AsyncMock(return_value=False)
    pool.acquire = MagicMock(return_value=acquire_cm)
    # The asyncpg pool also proxies these directly to a connection. Mirror the
    # mocked connection's behaviour so pool-direct queries are awaitable.
    pool.execute = AsyncMock(return_value=conn.execute.return_value)
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchrow = AsyncMock(side_effect=conn.fetchrow.side_effect,
                              return_value=conn.fetchrow.return_value)
    pool.fetchval = AsyncMock(return_value=conn.fetchval.return_value)
    return pool


def _conn():
    conn = MagicMock()
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)
    conn.execute = AsyncMock(return_value="UPDATE 1")
    conn.fetch = AsyncMock(return_value=[])
    conn.fetchrow = AsyncMock(return_value=None)
    conn.fetchval = AsyncMock(return_value=0)
    return conn


@pytest.mark.asyncio
async def test_claim_ticket_uses_assigned_is_null_guard():
    pool = _pool_with_conn(_conn())
    pool.fetchrow = AsyncMock(return_value={"id": 1, "assigned_to": 9, "status": "in_progress"})
    repo = SupportRepository(pool)
    result = await repo.claim_ticket(ticket_id=1, admin_id=9)
    assert result["assigned_to"] == 9
    sql = pool.fetchrow.await_args.args[0]
    assert "assigned_to IS NULL" in sql
    assert "in_progress" in sql


@pytest.mark.asyncio
async def test_claim_ticket_returns_none_when_already_taken():
    pool = _pool_with_conn(_conn())
    pool.fetchrow = AsyncMock(return_value=None)
    repo = SupportRepository(pool)
    assert await repo.claim_ticket(ticket_id=1, admin_id=9) is None


@pytest.mark.asyncio
async def test_edit_message_archives_previous_body():
    conn = _conn()
    conn.fetchrow = AsyncMock(side_effect=[
        {"id": 5, "body": "старый", "author_id": 3},
        {"id": 5, "body": "новый", "edited_at": "..."},
    ])
    repo = SupportRepository(_pool_with_conn(conn))
    await repo.edit_message(message_id=5, editor_id=3, new_body="новый")
    insert_calls = [c.args[0] for c in conn.execute.await_args_list]
    assert any("support.message_revisions" in sql for sql in insert_calls)


@pytest.mark.asyncio
async def test_edit_message_returns_none_when_missing():
    conn = _conn()
    conn.fetchrow = AsyncMock(return_value=None)
    repo = SupportRepository(_pool_with_conn(conn))
    assert await repo.edit_message(message_id=5, editor_id=3, new_body="новый") is None


@pytest.mark.asyncio
async def test_list_messages_groups_media_without_n_plus_1():
    conn = _conn()
    conn.fetch = AsyncMock(side_effect=[
        [{"id": 10, "ticket_id": 1, "author_id": 7, "author_role": "user",
          "body": "hi", "created_at": "t", "edited_at": None, "deleted_at": None},
         {"id": 11, "ticket_id": 1, "author_id": 7, "author_role": "user",
          "body": "", "created_at": "t", "edited_at": None, "deleted_at": None}],
        [{"message_id": 10, "url": "u1", "thumbnail_url": "t1", "sort_order": 0},
         {"message_id": 11, "url": "u2", "thumbnail_url": None, "sort_order": 0}],
    ])
    repo = SupportRepository(_pool_with_conn(conn))
    msgs = await repo.list_messages(ticket_id=1, since_id=0)
    # exactly two fetch calls: messages + media-in-one-query
    assert conn.fetch.await_count == 2
    assert msgs[0]["media"][0]["url"] == "u1"
    assert msgs[1]["media"][0]["url"] == "u2"


@pytest.mark.asyncio
async def test_list_messages_empty_skips_media_query():
    conn = _conn()
    conn.fetch = AsyncMock(return_value=[])
    repo = SupportRepository(_pool_with_conn(conn))
    msgs = await repo.list_messages(ticket_id=1, since_id=0)
    assert msgs == []
    # no message rows => no second media query
    assert conn.fetch.await_count == 1


@pytest.mark.asyncio
async def test_mark_read_rejects_unknown_reader():
    repo = SupportRepository(_pool_with_conn(_conn()))
    with pytest.raises(ValueError):
        await repo.mark_read(
            ticket_id=1, reader_id=7, reader_role="bogus", last_id=5
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("reader_role", ["user", "admin"])
async def test_mark_read_upserts_position_for_the_reader(reader_role):
    pool = _pool_with_conn(_conn())
    pool.fetchval = AsyncMock(return_value=5)
    repo = SupportRepository(pool)
    assert (
        await repo.mark_read(
            ticket_id=1, reader_id=7, reader_role=reader_role, last_id=5
        )
        == 5
    )
    sql = pool.fetchval.await_args.args[0]
    assert "support.ticket_reads" in sql
    assert "ON CONFLICT (ticket_id, reader_id, reader_role)" in sql
    # Позиция принадлежит читателю, а не тикету: старые колонки больше не пишутся.
    assert "assignee_last_read_id" not in sql
    assert "user_last_read_id" not in sql
    assert pool.fetchval.await_args.args[1:] == (1, 7, reader_role, 5)


@pytest.mark.asyncio
async def test_mark_read_clamps_to_existing_messages_and_never_rewinds():
    # Позицию присылает клиент, а на ней держатся и счётчик, и галочки у
    # собеседника: «прочитать» несуществующее сообщение или откатиться назад
    # нельзя.
    pool = _pool_with_conn(_conn())
    pool.fetchval = AsyncMock(return_value=3)
    repo = SupportRepository(pool)
    await repo.mark_read(ticket_id=1, reader_id=7, reader_role="user", last_id=999)
    sql = pool.fetchval.await_args.args[0]
    assert "LEAST" in sql and "MAX(id)" in sql
    assert "GREATEST" in sql


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reader_role,peer_column,peer_role",
    [("user", "t.assigned_to", "'admin'"), ("admin", "t.user_id", "'user'")],
)
async def test_read_state_returns_peer_position_of_the_other_side(
    reader_role, peer_column, peer_role
):
    pool = _pool_with_conn(_conn())
    pool.fetchrow = AsyncMock(return_value={"unread_count": 2, "peer_last_read_id": 8})
    repo = SupportRepository(pool)
    state = await repo.read_state(ticket_id=1, reader_id=7, reader_role=reader_role)
    assert state == {"unread_count": 2, "peer_last_read_id": 8}
    sql = pool.fetchrow.await_args.args[0]
    assert f"r.reader_id = {peer_column}" in sql
    assert f"r.reader_role = {peer_role}" in sql


@pytest.mark.asyncio
async def test_read_state_missing_ticket_is_empty():
    pool = _pool_with_conn(_conn())
    pool.fetchrow = AsyncMock(return_value=None)
    repo = SupportRepository(pool)
    assert await repo.read_state(ticket_id=404, reader_id=7, reader_role="user") == {
        "unread_count": 0,
        "peer_last_read_id": None,
    }


@pytest.mark.asyncio
async def test_is_admin_checks_user_type():
    pool = _pool_with_conn(_conn())
    pool.fetchval = AsyncMock(return_value=True)
    repo = SupportRepository(pool)
    assert await repo.is_admin(9) is True
    sql = pool.fetchval.await_args.args[0]
    assert "user_type = 'admin'" in sql


@pytest.mark.asyncio
async def test_create_ticket_inserts_ticket_message_media():
    conn = _conn()
    conn.fetchrow = AsyncMock(side_effect=[
        {"id": 1, "user_id": 7, "title": "T", "status": "new"},  # ticket
        {"id": 100, "ticket_id": 1},  # message
    ])
    repo = SupportRepository(_pool_with_conn(conn))
    ticket = await repo.create_ticket(
        user_id=7, title="T", body="hi", image_urls=["a", "b"],
    )
    assert ticket["id"] == 1
    # transaction used
    conn.transaction.assert_called_once()
    # media inserted for two urls
    media_calls = [c for c in conn.execute.await_args_list if "support.media" in c.args[0]]
    assert len(media_calls) == 2


@pytest.mark.asyncio
async def test_close_ticket_guards_not_already_closed():
    pool = _pool_with_conn(_conn())
    pool.fetchrow = AsyncMock(return_value={"id": 1, "status": "closed"})
    repo = SupportRepository(pool)
    result = await repo.close_ticket(ticket_id=1, closed_by=9)
    sql = pool.fetchrow.await_args.args[0]
    assert "status <> 'closed'" in sql or "status<>'closed'" in sql
    assert result["status"] == "closed"


@pytest.mark.asyncio
async def test_close_ticket_returns_none_when_already_closed():
    pool = _pool_with_conn(_conn())
    pool.fetchrow = AsyncMock(return_value=None)
    repo = SupportRepository(pool)
    assert await repo.close_ticket(ticket_id=1, closed_by=9) is None


@pytest.mark.asyncio
async def test_soft_delete_message_returns_true_when_changed():
    pool = _pool_with_conn(_conn())
    pool.execute = AsyncMock(return_value="UPDATE 1")
    repo = SupportRepository(pool)
    assert await repo.soft_delete_message(message_id=5) is True


@pytest.mark.asyncio
async def test_soft_delete_message_returns_false_when_no_row():
    pool = _pool_with_conn(_conn())
    pool.execute = AsyncMock(return_value="UPDATE 0")
    repo = SupportRepository(pool)
    assert await repo.soft_delete_message(message_id=5) is False


@pytest.mark.asyncio
async def test_update_note_returns_true_when_updated():
    pool = _pool_with_conn(_conn())
    pool.execute = AsyncMock(return_value="UPDATE 1")
    repo = SupportRepository(pool)
    assert await repo.update_note(ticket_id=1, admin_id=9, note="заметка") is True


@pytest.mark.asyncio
async def test_assign_ticket_inserts_system_message_authored_by_sender():
    conn = _conn()
    conn.fetchrow = AsyncMock(return_value={"id": 1, "assigned_to": 9, "status": "in_progress"})
    repo = SupportRepository(_pool_with_conn(conn))
    result = await repo.assign_ticket(ticket_id=1, admin_id=9, acting_admin_id=4)
    assert result["assigned_to"] == 9
    system_calls = [
        c for c in conn.execute.await_args_list
        if "support.messages" in c.args[0] and "'system'" in c.args[0]
    ]
    assert len(system_calls) == 1
    # Автор записи «Тикет передан» — тот, кто передал (4), а не получатель (9):
    # иначе получателю она приходит как его собственное сообщение.
    assert system_calls[0].args[2] == 4


@pytest.mark.asyncio
async def test_assign_ticket_guards_on_current_assignee():
    # Между проверкой в сервисе и этим UPDATE тикет мог уйти другому админу.
    conn = _conn()
    conn.fetchrow = AsyncMock(return_value={"id": 1, "assigned_to": 9})
    repo = SupportRepository(_pool_with_conn(conn))
    await repo.assign_ticket(ticket_id=1, admin_id=9, acting_admin_id=4)
    sql = conn.fetchrow.await_args.args[0]
    assert "assigned_to = $3" in sql
    assert conn.fetchrow.await_args.args[1:] == (1, 9, 4)


@pytest.mark.asyncio
async def test_assign_ticket_does_not_touch_read_positions():
    # Позиции персональные: у нового исполнителя строки обычно нет, значит тред
    # непрочитан целиком. Раньше он наследовал позицию предыдущего.
    conn = _conn()
    conn.fetchrow = AsyncMock(return_value={"id": 1, "assigned_to": 9})
    repo = SupportRepository(_pool_with_conn(conn))
    await repo.assign_ticket(ticket_id=1, admin_id=9, acting_admin_id=4)
    all_sql = conn.fetchrow.await_args.args[0] + "".join(
        c.args[0] for c in conn.execute.await_args_list
    )
    assert "ticket_reads" not in all_sql


@pytest.mark.asyncio
async def test_assign_ticket_returns_none_when_missing():
    conn = _conn()
    conn.fetchrow = AsyncMock(return_value=None)
    repo = SupportRepository(_pool_with_conn(conn))
    assert await repo.assign_ticket(ticket_id=1, admin_id=9, acting_admin_id=4) is None


@pytest.mark.asyncio
async def test_list_user_tickets_active_filter():
    conn = _conn()
    repo = SupportRepository(_pool_with_conn(conn))
    pool = _pool_with_conn(conn)
    pool.fetch = AsyncMock(return_value=[])
    repo = SupportRepository(pool)
    await repo.list_user_tickets(user_id=7, status_filter="active")
    sql = pool.fetch.await_args.args[0]
    assert "status <> 'closed'" in sql or "status <> 'closed'" in sql
    assert "unread_count" in sql


@pytest.mark.asyncio
async def test_list_admin_tickets_mine_filter():
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetch = AsyncMock(return_value=[])
    repo = SupportRepository(pool)
    await repo.list_admin_tickets(admin_id=9, ticket_filter="mine")
    sql = pool.fetch.await_args.args[0]
    assert "assigned_to" in sql
    assert "unread_count" in sql
    # "mine" использует $1 — admin_id обязан быть передан как аргумент.
    assert pool.fetch.await_args.args[1:] == (9,)


@pytest.mark.asyncio
@pytest.mark.parametrize("ticket_filter", ["new", "mine", "all"])
async def test_list_admin_tickets_counts_unread_for_the_viewer(ticket_filter):
    # Раньше в "new"/"all" параметров не было вовсе, и unread_count считался по
    # позиции исполнителя — то есть по чужой. В неназначенном тикете он не
    # обнулялся ничем.
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetch = AsyncMock(return_value=[])
    repo = SupportRepository(pool)
    await repo.list_admin_tickets(admin_id=9, ticket_filter=ticket_filter)
    sql = pool.fetch.await_args.args[0]
    assert "r.reader_id = $1" in sql
    assert "r.reader_role = 'admin'" in sql
    assert "assignee_last_read_id" not in sql
    assert pool.fetch.await_args.args[1:] == (9,)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["user", "admin"])
async def test_list_tickets_carry_last_message_preview(kind):
    # Вторая строка списка обращений. Проверяется именно SQL, а не результат:
    # превью — это подзапрос, и потерять его при следующей правке запроса легко,
    # а список продолжит отвечать 200 с пустой строкой.
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetch = AsyncMock(return_value=[])
    repo = SupportRepository(pool)
    if kind == "user":
        await repo.list_user_tickets(user_id=7, status_filter="active")
    else:
        await repo.list_admin_tickets(admin_id=9, ticket_filter="all")
    sql = pool.fetch.await_args.args[0]
    assert "last_message_preview" in sql
    assert "last_message_author_role" in sql
    # Удалённые в превью не попадают: «Сообщение удалено» в списке напоминало бы
    # ровно о том, что человек убрал.
    assert "m.deleted_at IS NULL" in sql
    # Одним LATERAL, а не двумя коррелированными подзапросами на два поля.
    assert sql.count("LEFT JOIN LATERAL") == 1


@pytest.mark.asyncio
async def test_add_message_reopens_closed_ticket():
    conn = _conn()
    conn.fetchrow = AsyncMock(return_value={
        "id": 200, "ticket_id": 1, "author_id": 7, "author_role": "user",
        "body": "снова", "created_at": "t", "edited_at": None, "deleted_at": None,
    })
    conn.fetch = AsyncMock(return_value=[])
    repo = SupportRepository(_pool_with_conn(conn))
    msg = await repo.add_message(
        ticket_id=1, author_id=7, author_role="user", body="снова", image_urls=[],
    )
    assert msg["id"] == 200
    assert "media" in msg
    update_calls = [c.args[0] for c in conn.execute.await_args_list if "UPDATE support.tickets" in c.args[0]]
    assert any("last_message_at" in sql for sql in update_calls)


@pytest.mark.asyncio
async def test_user_unread_total_returns_int():
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetchval = AsyncMock(return_value=4)
    repo = SupportRepository(pool)
    assert await repo.user_unread_total(7) == 4


@pytest.mark.asyncio
async def test_user_unread_counts_only_admin_replies():
    # Служебные ('system') сообщения не должны попадать в счётчик непрочитанного
    # у пользователя — только реальные ответы поддержки ('admin').
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetchval = AsyncMock(return_value=0)
    repo = SupportRepository(pool)
    await repo.user_unread_total(7)
    sql = pool.fetchval.await_args.args[0]
    assert "author_role = 'admin'" in sql
    assert "author_role <> 'user'" not in sql


@pytest.mark.asyncio
async def test_admin_unread_total_returns_breakdown():
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetchrow = AsyncMock(return_value={"unread_messages": 11, "new_tickets": 3})
    repo = SupportRepository(pool)
    assert await repo.admin_unread_total(9) == {
        "count": 11,
        "new_tickets": 3,
        "unread_messages": 11,
    }


@pytest.mark.asyncio
async def test_admin_unread_total_is_personal_and_clearable():
    # Раньше слагаемым было глобальное COUNT(*) WHERE status='new': одинаковое
    # у всех админов и не гасимое прочтением. Теперь и новые тикеты считаются
    # по позиции смотрящего.
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetchrow = AsyncMock(return_value={"unread_messages": 0, "new_tickets": 0})
    repo = SupportRepository(pool)
    await repo.admin_unread_total(9)
    sql = pool.fetchrow.await_args.args[0]
    assert "r.reader_id = $1" in sql
    assert "COUNT(*) FROM support.tickets WHERE status = 'new'" not in sql
    # Закрытые тикеты не держат бейдж.
    assert "t.status <> 'closed'" in sql


@pytest.mark.asyncio
async def test_user_unread_total_excludes_closed_tickets():
    # Непрочитанный ответ в закрытом тикете держал бейдж, а вкладка «Активные»,
    # куда ведёт клик, была пуста.
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetchval = AsyncMock(return_value=0)
    repo = SupportRepository(pool)
    await repo.user_unread_total(7)
    sql = pool.fetchval.await_args.args[0]
    assert "t.status <> 'closed'" in sql


@pytest.mark.asyncio
async def test_list_revisions_orders_desc():
    conn = _conn()
    pool = _pool_with_conn(conn)
    pool.fetch = AsyncMock(return_value=[
        {"previous_body": "v2", "edited_at": "t2"},
        {"previous_body": "v1", "edited_at": "t1"},
    ])
    repo = SupportRepository(pool)
    revs = await repo.list_revisions(5)
    assert revs[0]["previous_body"] == "v2"
    sql = pool.fetch.await_args.args[0]
    assert "ORDER BY edited_at DESC" in sql
