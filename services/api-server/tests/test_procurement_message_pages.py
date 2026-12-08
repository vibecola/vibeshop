"""Обсуждение заявки страницами: открытие ветки — последние сообщения, старшие — листанием вверх."""
# ruff: noqa: F811 — фикстуры сервиса дизайнера импортированы из его тестов

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.procurement import THREAD_PAGE_DEFAULT
from app.repositories.procurement import ProcurementRepository
from tests.test_procurement_designer_service import (  # noqa: F401 — фикстуры сервиса дизайнера
    NOW,
    SPECIALIST_USER,
    catalog,
    categorizer,
    conn,
    notifier,
    pool,
    repo,
    service_n,
    specialists,
)


def row(i: int) -> dict:
    return {
        "id": i, "request_id": 5, "company_id": 2, "sender_role": "company", "text": f"m{i}",
        "quote_text": None, "quote_sender": None, "read_at": None, "created_at": NOW, "edited_at": None,
        "files": [],
    }


def fake_conn(rows: list[dict], total: int) -> MagicMock:
    c = MagicMock()
    c.fetch = AsyncMock(return_value=rows)
    c.fetchrow = AsyncMock(return_value={"total": total, "unread_count": total})
    c.execute = AsyncMock()
    return c


@pytest.mark.asyncio
async def test_opening_a_thread_reads_the_newest_page_in_order_and_marks_it_read():
    # База отдаёт от новых к старым и на одну строку больше страницы.
    c = fake_conn([row(9), row(8), row(7), row(6)], total=9)
    page = await ProcurementRepository(None).list_thread_messages(5, 2, "designer", limit=3, conn=c)

    assert [m["id"] for m in page["messages"]] == [7, 8, 9]
    assert page["has_more"] is True
    assert page["total"] == 9
    assert c.fetch.await_args.args[3:] == (None, 4)
    c.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_older_page_does_not_mark_anything_and_ends_the_thread():
    c = fake_conn([row(2), row(1)], total=9)
    page = await ProcurementRepository(None).list_thread_messages(5, 2, "designer", before_id=3, limit=3, conn=c)

    assert [m["id"] for m in page["messages"]] == [1, 2]
    assert page["has_more"] is False
    assert c.fetch.await_args.args[3:] == (3, 4)
    c.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_chat_preview_reports_thread_unread_count_without_marking_it():
    c = fake_conn([row(9), row(8)], total=9)
    page = await ProcurementRepository(None).list_thread_messages(5, 2, "company", limit=2, conn=c, mark_read=False)

    assert page["unread_count"] == 9
    c.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_designer_service_passes_the_page_through(service_n, repo):
    repo.get_request_project_id = AsyncMock(return_value=11)
    repo.list_thread_messages = AsyncMock(
        return_value={"messages": [row(4) | {"sender_role": "designer"}], "has_more": True, "total": 40}
    )

    res = await service_n.list_request_messages(SPECIALIST_USER, 5, 2, before_id=5)

    repo.list_thread_messages.assert_awaited_once_with(5, 2, "designer", before_id=5, limit=THREAD_PAGE_DEFAULT)
    assert res.has_more is True
    assert res.total == 40
    assert [m.id for m in res.messages] == [4]
