# tests/test_support_service.py
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.services.support import SupportService


def _user(uid, role="specialist"):
    return {"id": uid, "user_type": role}


@pytest.mark.asyncio
async def test_user_cannot_read_foreign_ticket():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 999, "status": "new"})
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.get_user_ticket(ticket_id=1, current_user=_user(7))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_claim_conflict_returns_409():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "new", "assigned_to": None})
    repo.claim_ticket = AsyncMock(return_value=None)
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.claim(ticket_id=1, current_user=_user(9, "admin"))
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_non_assignee_admin_cannot_post():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8})
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.post_admin_message(
            ticket_id=1, body_model=MagicMock(body="hi", image_urls=[]),
            current_user=_user(9, "admin"),
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_edit_foreign_message_forbidden():
    repo = MagicMock()
    repo.get_message = AsyncMock(return_value={"id": 5, "author_id": 8, "deleted_at": None, "ticket_id": 1})
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.edit_message(message_id=5, body_model=MagicMock(body="x"), current_user=_user(7))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_revisions_admin_only():
    repo = MagicMock()
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.get_revisions(message_id=5, current_user=_user(7, "specialist"))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_deleted_message_body_is_masked():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8})
    repo.list_messages = AsyncMock(return_value=[
        {"id": 5, "author_id": 7, "author_role": "user", "body": "секрет",
         "deleted_at": "2026-06-14", "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock()
    service = SupportService(repo)
    msgs = await service.poll_user_messages(ticket_id=1, since_id=0, current_user=_user(7))
    assert msgs[0].body == "Сообщение удалено"
    assert msgs[0].is_deleted is True
    assert msgs[0].media == []

@pytest.mark.asyncio
async def test_deleted_admin_answer_is_hidden_from_user():
    # Автор обращения не должен видеть даже след от удалённого ответа поддержки:
    # плашка «Сообщение удалено» сама сообщает, что ему что-то написали и
    # передумали. Позиция прочтения при этом идёт по сырому списку — иначе
    # скрытое сообщение навсегда осталось бы непрочитанным.
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 3, "author_id": 7, "author_role": "user", "body": "не работает",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
        {"id": 9, "author_id": 8, "author_role": "admin", "body": "не в тот тикет",
         "deleted_at": "2026-06-14", "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock(return_value=9)
    repo.read_state = AsyncMock(return_value={"unread_count": 0, "peer_last_read_id": 3})
    service = SupportService(repo)
    detail = await service.get_user_ticket(ticket_id=1, current_user=_user(7))
    assert [m.id for m in detail.messages] == [3]
    repo.mark_read.assert_awaited_once_with(
        ticket_id=1, reader_id=7, reader_role="user", last_id=9
    )


@pytest.mark.asyncio
async def test_deleted_admin_answer_stays_visible_to_admins():
    # В админке плашка остаётся: она держит ход разговора для того, кто читает
    # тикет после коллеги.
    repo = MagicMock()
    repo.get_ticket_with_meta = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 9, "author_id": 8, "author_role": "admin", "body": "не в тот тикет",
         "deleted_at": "2026-06-14", "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock(return_value=9)
    repo.read_state = AsyncMock(return_value={"unread_count": 0, "peer_last_read_id": None})
    service = SupportService(repo)
    detail = await service.get_admin_ticket(ticket_id=1, current_user=_user(8, "admin"))
    assert [m.id for m in detail.messages] == [9]
    assert detail.messages[0].is_deleted is True
    assert detail.messages[0].body == "Сообщение удалено"


@pytest.mark.asyncio
async def test_poll_hides_admin_deletion_but_keeps_the_users_own():
    # Своё удалённое сообщение автор обращения по-прежнему видит плашкой: он сам
    # его убрал, и пропажа выглядела бы сбоем отправки.
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8})
    repo.list_messages = AsyncMock(return_value=[
        {"id": 4, "author_id": 7, "author_role": "user", "body": "опечатка",
         "deleted_at": "2026-06-14", "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
        {"id": 5, "author_id": 8, "author_role": "admin", "body": "не в тот тикет",
         "deleted_at": "2026-06-14", "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock()
    service = SupportService(repo)
    msgs = await service.poll_user_messages(ticket_id=1, since_id=0, current_user=_user(7))
    assert [m.id for m in msgs] == [4]
    assert msgs[0].body == "Сообщение удалено"


# --- Additional coverage ---


@pytest.mark.asyncio
async def test_get_user_ticket_not_found_404():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value=None)
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.get_user_ticket(ticket_id=1, current_user=_user(7))
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_get_user_ticket_marks_read_with_max_id():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 3, "author_id": 8, "author_role": "admin", "body": "hi",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
        {"id": 9, "author_id": 7, "author_role": "user", "body": "yo",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock(return_value=9)
    repo.read_state = AsyncMock(
        return_value={"unread_count": 0, "peer_last_read_id": 3}
    )
    service = SupportService(repo)
    detail = await service.get_user_ticket(ticket_id=1, current_user=_user(7))
    repo.mark_read.assert_awaited_once_with(
        ticket_id=1, reader_id=7, reader_role="user", last_id=9
    )
    # Позиция собеседника доезжает в карточку — по ней клиент рисует галочки.
    assert detail.peer_last_read_id == 3
    assert detail.id == 1
    # is_mine correct: message author 7 == current user 7
    mine = [m for m in detail.messages if m.id == 9][0]
    assert mine.is_mine is True
    other = [m for m in detail.messages if m.id == 3][0]
    assert other.is_mine is False


@pytest.mark.asyncio
async def test_get_user_ticket_no_messages_no_mark_read():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "new", "assigned_to": None,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[])
    repo.mark_read = AsyncMock()
    repo.read_state = AsyncMock(
        return_value={"unread_count": 0, "peer_last_read_id": None}
    )
    service = SupportService(repo)
    await service.get_user_ticket(ticket_id=1, current_user=_user(7))
    repo.mark_read.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_user_ticket_can_skip_marking_read():
    # Клиент с вебсокетом догоняет пропущенное после разрыва связи и не должен
    # гасить бейдж, пока вкладка в фоне: отметку он ставит отдельным запросом.
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 3, "author_id": 8, "author_role": "admin", "body": "hi",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock()
    repo.read_state = AsyncMock(
        return_value={"unread_count": 1, "peer_last_read_id": None}
    )
    service = SupportService(repo)
    detail = await service.get_user_ticket(
        ticket_id=1, current_user=_user(7), mark_read=False
    )
    repo.mark_read.assert_not_awaited()
    assert detail.unread_count == 1


@pytest.mark.asyncio
async def test_mark_user_read_rejects_foreign_ticket():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "new", "assigned_to": None,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.mark_read = AsyncMock()
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.mark_user_read(
            ticket_id=1, last_message_id=5, current_user=_user(99)
        )
    assert exc.value.status_code == 403
    repo.mark_read.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_reading_foreign_ticket_marks_own_position():
    # Раньше отметку ставил только исполнитель, поэтому в неназначенном тикете
    # счётчик не обнулялся вообще ничем. Позиция теперь персональная.
    repo = MagicMock()
    repo.get_ticket_with_meta = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 4, "author_id": 7, "author_role": "user", "body": "hi",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock(return_value=4)
    repo.read_state = AsyncMock(
        return_value={"unread_count": 0, "peer_last_read_id": None}
    )
    service = SupportService(repo)
    detail = await service.get_admin_ticket(ticket_id=1, current_user=_user(9, "admin"))
    assert detail.id == 1
    repo.mark_read.assert_awaited_once_with(
        ticket_id=1, reader_id=9, reader_role="admin", last_id=4
    )


@pytest.mark.asyncio
async def test_admin_ticket_assignee_marks_read():
    repo = MagicMock()
    repo.get_ticket_with_meta = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 4, "author_id": 7, "author_role": "user", "body": "hi",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock(return_value=4)
    repo.read_state = AsyncMock(
        return_value={"unread_count": 0, "peer_last_read_id": 4}
    )
    service = SupportService(repo)
    await service.get_admin_ticket(ticket_id=1, current_user=_user(8, "admin"))
    repo.mark_read.assert_awaited_once_with(
        ticket_id=1, reader_id=8, reader_role="admin", last_id=4
    )


@pytest.mark.asyncio
async def test_admin_gate_on_list_admin_tickets():
    repo = MagicMock()
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.list_admin_tickets(ticket_filter="all", current_user=_user(7, "specialist"))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_edit_deleted_message_400():
    repo = MagicMock()
    repo.get_message = AsyncMock(return_value={"id": 5, "author_id": 7, "deleted_at": "2026-06-14", "ticket_id": 1})
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.edit_message(message_id=5, body_model=MagicMock(body="x"), current_user=_user(7))
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_edit_message_not_found_404():
    repo = MagicMock()
    repo.get_message = AsyncMock(return_value=None)
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.edit_message(message_id=5, body_model=MagicMock(body="x"), current_user=_user(7))
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_delete_foreign_message_forbidden():
    repo = MagicMock()
    repo.get_message = AsyncMock(return_value={"id": 5, "author_id": 8, "deleted_at": None, "ticket_id": 1})
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.delete_message(message_id=5, current_user=_user(7))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_post_user_message_success():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "new", "assigned_to": None})
    repo.add_message = AsyncMock(return_value={
        "id": 10, "author_id": 7, "author_role": "user", "body": "hi",
        "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": [],
    })
    service = SupportService(repo)
    msg = await service.post_user_message(
        ticket_id=1, body_model=MagicMock(body="hi", image_urls=[]), current_user=_user(7),
    )
    assert msg.id == 10
    assert msg.is_mine is True
    repo.add_message.assert_awaited_once()
    assert repo.add_message.call_args.kwargs["author_role"] == "user"


@pytest.mark.asyncio
async def test_create_ticket_returns_detail():
    repo = MagicMock()
    repo.create_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "new", "assigned_to": None,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[
        {"id": 1, "author_id": 7, "author_role": "user", "body": "hi",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    service = SupportService(repo)
    detail = await service.create_ticket(
        body_model=MagicMock(title="T", body="hi", image_urls=[]), current_user=_user(7),
    )
    assert detail.id == 1
    assert len(detail.messages) == 1


@pytest.mark.asyncio
async def test_assign_non_assignee_forbidden():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8})
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.assign(ticket_id=1, target_admin_id=10, current_user=_user(9, "admin"))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_author_id_none_coerced_to_zero():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "new", "assigned_to": None})
    repo.list_messages = AsyncMock(return_value=[
        {"id": 1, "author_id": None, "author_role": "user", "body": "hi",
         "deleted_at": None, "edited_at": None, "created_at": "2026-06-14T00:00:00", "media": []},
    ])
    repo.mark_read = AsyncMock()
    service = SupportService(repo)
    msgs = await service.poll_user_messages(ticket_id=1, since_id=0, current_user=_user(7))
    assert msgs[0].author_id == 0
    assert msgs[0].is_mine is False


@pytest.mark.asyncio
async def test_media_mapped_for_normal_message():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7, "status": "new", "assigned_to": None})
    repo.list_messages = AsyncMock(return_value=[
        {"id": 1, "author_id": 7, "author_role": "user", "body": "hi",
         "deleted_at": None, "edited_at": "2026-06-14T01:00:00", "created_at": "2026-06-14T00:00:00",
         "media": [{"url": "u1", "thumbnail_url": "t1", "sort_order": 0}]},
    ])
    repo.mark_read = AsyncMock()
    service = SupportService(repo)
    msgs = await service.poll_user_messages(ticket_id=1, since_id=0, current_user=_user(7))
    assert msgs[0].is_edited is True
    assert len(msgs[0].media) == 1
    assert msgs[0].media[0].url == "u1"


def _assign_repo(assigned_to=8):
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": assigned_to,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.is_admin = AsyncMock(return_value=True)
    repo.assign_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 9,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.list_messages = AsyncMock(return_value=[])
    return repo


@pytest.mark.asyncio
async def test_assign_rejects_non_admin_target():
    # Раньше чужой id уезжал во внешний ключ и возвращался 500-й, а id обычного
    # пользователя уводил тикет из очереди так, что он не попадал ни в чьи «мои».
    repo = _assign_repo()
    repo.is_admin = AsyncMock(return_value=False)
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.assign(ticket_id=1, target_admin_id=555, current_user=_user(8, "admin"))
    assert exc.value.status_code == 400
    repo.assign_ticket.assert_not_awaited()


@pytest.mark.asyncio
async def test_assign_rejects_self():
    repo = _assign_repo()
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.assign(ticket_id=1, target_admin_id=8, current_user=_user(8, "admin"))
    assert exc.value.status_code == 400
    repo.assign_ticket.assert_not_awaited()


@pytest.mark.asyncio
async def test_assign_conflict_when_ticket_moved_meanwhile():
    # UPDATE идёт с условием assigned_to = я; пустой результат означает, что
    # тикет успели передать между проверкой и записью, а не что он исчез.
    repo = _assign_repo()
    repo.assign_ticket = AsyncMock(return_value=None)
    service = SupportService(repo)
    with pytest.raises(HTTPException) as exc:
        await service.assign(ticket_id=1, target_admin_id=9, current_user=_user(8, "admin"))
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_assign_passes_acting_admin():
    repo = _assign_repo()
    service = SupportService(repo)
    await service.assign(ticket_id=1, target_admin_id=9, current_user=_user(8, "admin"))
    kwargs = repo.assign_ticket.await_args.kwargs
    assert kwargs["admin_id"] == 9
    assert kwargs["acting_admin_id"] == 8


@pytest.mark.asyncio
async def test_deleted_author_message_is_not_mine_for_service_token():
    # У машинного вызова по service-токену id равен нулю, и сообщения авторов,
    # удалённых через ON DELETE SET NULL, становились для него «своими».
    repo = MagicMock()
    service = SupportService(repo)
    msg = service._map_message(
        {"id": 1, "author_id": None, "author_role": "user", "body": "x",
         "deleted_at": None, "edited_at": None,
         "created_at": "2026-06-14T00:00:00", "media": []},
        {"id": 0, "user_type": "admin"},
    )
    assert msg.author_id == 0
    assert msg.is_mine is False


# --- Публикация живых событий ---


def _events_repo():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
        "title": "T", "created_at": "2026-06-14T00:00:00",
    })
    repo.add_message = AsyncMock(return_value={
        "id": 5, "ticket_id": 1, "author_id": 7, "author_role": "user",
        "body": "hi", "deleted_at": None, "edited_at": None,
        "created_at": "2026-06-14T00:00:00", "media": [],
    })
    return repo


@pytest.mark.asyncio
async def test_new_message_is_announced_with_raw_author_id():
    # author_id едет отдельно от тела: is_mine зависит от получателя и
    # проставляется при выдаче, а не здесь.
    repo = _events_repo()
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.post_user_message(
        ticket_id=1, body_model=MagicMock(body="hi", image_urls=[]), current_user=_user(7)
    )
    events.message_created.assert_called_once()
    kwargs = events.message_created.call_args.kwargs
    assert kwargs["author_id"] == 7
    assert kwargs["message"]["id"] == 5
    events.ticket_updated.assert_not_called()


@pytest.mark.asyncio
async def test_reply_into_closed_ticket_announces_reopen():
    # Правило переоткрытия живёт в SQL самого add_message; сервис перечитывает
    # статус, а не повторяет его второй копией.
    repo = _events_repo()
    repo.get_ticket = AsyncMock(side_effect=[
        {"id": 1, "user_id": 7, "status": "closed", "assigned_to": 8,
         "title": "T", "created_at": "2026-06-14T00:00:00"},
        {"id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
         "title": "T", "created_at": "2026-06-14T00:00:00"},
    ])
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.post_user_message(
        ticket_id=1, body_model=MagicMock(body="hi", image_urls=[]), current_user=_user(7)
    )
    events.ticket_updated.assert_called_once()
    assert events.ticket_updated.call_args.kwargs["ticket"]["status"] == "in_progress"


@pytest.mark.asyncio
async def test_edit_is_announced_because_polling_never_delivered_it():
    # Опрос с `since` спрашивает только про сообщения новее последнего
    # известного id, поэтому правки не доезжали до второй стороны вовсе.
    repo = MagicMock()
    repo.get_message = AsyncMock(return_value={
        "id": 5, "ticket_id": 1, "author_id": 7, "deleted_at": None,
    })
    repo.edit_message = AsyncMock(return_value={
        "id": 5, "ticket_id": 1, "author_id": 7, "author_role": "user",
        "body": "правка", "deleted_at": None, "edited_at": "2026-06-14T01:00:00",
        "created_at": "2026-06-14T00:00:00", "media": [],
    })
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7})
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.edit_message(
        message_id=5, body_model=MagicMock(body="правка"), current_user=_user(7)
    )
    events.message_updated.assert_called_once()
    assert events.message_updated.call_args.kwargs["ticket_user_id"] == 7


@pytest.mark.asyncio
async def test_delete_is_announced():
    repo = MagicMock()
    repo.get_message = AsyncMock(return_value={
        "id": 5, "ticket_id": 1, "author_id": 7, "deleted_at": None,
    })
    repo.soft_delete_message = AsyncMock(return_value=True)
    repo.get_ticket = AsyncMock(return_value={"id": 1, "user_id": 7})
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.delete_message(message_id=5, current_user=_user(7))
    events.message_deleted.assert_called_once_with(
        ticket_id=1, ticket_user_id=7, message_id=5
    )


@pytest.mark.asyncio
async def test_user_read_announces_receipt():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "in_progress", "assigned_to": 8,
    })
    repo.mark_read = AsyncMock(return_value=9)
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.mark_user_read(ticket_id=1, last_message_id=12, current_user=_user(7))
    kwargs = events.ticket_read.call_args.kwargs
    # В событие уходит записанная позиция, а не запрошенная.
    assert kwargs["last_read_id"] == 9
    assert kwargs["reader_role"] == "user"


@pytest.mark.asyncio
async def test_only_assignee_read_shows_ticks_to_the_user():
    # «Прочитал» от заглянувшего в очередь администратора означало бы для
    # автора, что его вопросом занимаются, хотя тикет по-прежнему ничей.
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "new", "assigned_to": None,
    })
    repo.mark_read = AsyncMock(return_value=4)
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.mark_admin_read(
        ticket_id=1, last_message_id=4, current_user=_user(9, "admin")
    )
    events.ticket_read.assert_not_called()


@pytest.mark.asyncio
async def test_closing_already_closed_ticket_announces_nothing():
    repo = MagicMock()
    repo.get_ticket = AsyncMock(return_value={
        "id": 1, "user_id": 7, "status": "closed", "assigned_to": 8,
    })
    repo.close_ticket = AsyncMock(return_value=None)
    events = MagicMock()
    service = SupportService(repo, events=events)
    await service.close_ticket(ticket_id=1, current_user=_user(7))
    events.ticket_updated.assert_not_called()


@pytest.mark.asyncio
async def test_service_works_without_a_bus():
    # Redis недоступен — чат деградирует до опроса, а не ломается.
    repo = _events_repo()
    service = SupportService(repo)
    msg = await service.post_user_message(
        ticket_id=1, body_model=MagicMock(body="hi", image_urls=[]), current_user=_user(7)
    )
    assert msg.id == 5
