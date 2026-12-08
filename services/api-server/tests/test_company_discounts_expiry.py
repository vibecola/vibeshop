"""Истечение скидок компаний по сроку (NEC-612)."""

import inspect
from unittest.mock import AsyncMock, MagicMock

import pytest

from app import main
from app.models.activity import ActivityActorKind, ActivityEntity
from app.services import company_discounts as module


@pytest.fixture
def patched(monkeypatch):
    repo = MagicMock()
    repo.expire_due = AsyncMock(return_value=[
        {"id": 1, "company_id": 7},
        {"id": 2, "company_id": 9},
    ])
    monkeypatch.setattr(module, "CompanyDiscountRepository", lambda pool: repo)
    monkeypatch.setattr(module, "record_user_activity", AsyncMock())
    return repo


@pytest.mark.asyncio
async def test_expiry_does_not_reindex(patched):
    # Поиск скидку не показывает: закрытие строки не требует ресинка.
    assert not hasattr(module, "resync_company_products")
    assert await module.expire_due_discounts(MagicMock()) == 2


@pytest.mark.asyncio
async def test_expiry_is_logged_as_a_machine_actor(patched):
    await module.expire_due_discounts(MagicMock())

    kwargs = module.record_user_activity.await_args_list[0].kwargs
    assert kwargs["entity_type"] == ActivityEntity.COMPANY_DISCOUNT
    assert kwargs["actor_kind"] == ActivityActorKind.SYSTEM
    assert kwargs["actor_label"] == "discount-expiry"
    assert kwargs["company_id"] == 7


@pytest.mark.asyncio
async def test_nothing_due_touches_nothing(patched):
    patched.expire_due.return_value = []

    assert await module.expire_due_discounts(MagicMock()) == 0
    module.record_user_activity.assert_not_awaited()


def test_loop_is_started_and_stopped_with_the_app():
    source = inspect.getsource(main.lifespan)
    assert "_company_discount_expiry_loop(app.state.pool)" in source
    assert "company_discount_expiry_task.cancel()" in source


def test_loop_runs_before_its_first_sleep():
    # Сервис перезапускается на каждой выкладке: скидка, истёкшая за это
    # время, не должна ждать ещё один интервал.
    source = inspect.getsource(main._company_discount_expiry_loop)
    assert source.index("await expire_due_discounts(") < source.index("asyncio.sleep")


def test_loop_has_no_separate_catch_up_mode():
    source = inspect.getsource(main._company_discount_expiry_loop)
    assert "catch_up" not in source
