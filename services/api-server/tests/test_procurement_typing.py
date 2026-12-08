"""«Печатает…» в обсуждении заявки: кадр сокета доходит только до собеседника и только по праву."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.routers.support_ws import _handle_procurement_typing

ROW = {"designer_user_id": 10, "company_user_id": 20, "company_sees": True, "chat_open": True}


def _app(events):
    return SimpleNamespace(state=SimpleNamespace(pool=MagicMock(), procurement_events=events))


async def _run(user_id, row=ROW, request_id=5, company_id=7):
    events = MagicMock()
    conn = SimpleNamespace(user_id=user_id)
    with patch(
        "app.routers.support_ws.ProcurementRepository.thread_participants", new=AsyncMock(return_value=row)
    ):
        await _handle_procurement_typing(conn, _app(events), request_id, company_id)
    return events


@pytest.mark.asyncio
async def test_designer_typing_goes_to_the_company_only():
    events = await _run(10)
    events.typing.assert_called_once_with(5, 7, "designer", [20])


@pytest.mark.asyncio
async def test_company_typing_goes_to_the_designer_only():
    events = await _run(20)
    events.typing.assert_called_once_with(5, 7, "company", [10])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id,row",
    [
        (99, ROW),  # посторонний
        (20, {**ROW, "company_sees": False}),  # компании заявка не видна
        (10, {**ROW, "chat_open": False}),  # заявка закрыта
        (10, None),  # заявки нет
    ],
)
async def test_typing_without_the_right_is_dropped(user_id, row):
    events = await _run(user_id, row)
    events.typing.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("request_id,company_id", [("5", 7), (5, None), (True, 7)])
async def test_malformed_frame_is_dropped_before_any_query(request_id, company_id):
    events = MagicMock()
    lookup = AsyncMock(return_value=ROW)
    with patch("app.routers.support_ws.ProcurementRepository.thread_participants", new=lookup):
        await _handle_procurement_typing(SimpleNamespace(user_id=10), _app(events), request_id, company_id)
    lookup.assert_not_awaited()
    events.typing.assert_not_called()
