"""Правила скидки компании (NEC-612)."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import asyncpg
import pytest
from fastapi import HTTPException

from app.models.activity import ActivityAction, ActivityEntity
from app.models.company_discounts import CompanyDiscountSet
from app.services import company_discounts as module
from app.services.company_discounts import CompanyDiscountService, ends_at_for

COMPANY = {"id": 42, "user_type": "company"}
MSK = ZoneInfo("Europe/Moscow")


def _row(discount_id: int = 2, percent: int = 10, scope: str = "all", **extra) -> dict:
    row = {
        "id": discount_id, "company_id": 7, "percent": percent, "scope": scope,
        "ends_at": datetime(2026, 10, 20, 21, 0, tzinfo=UTC),
        "created_at": datetime(2026, 10, 9, 12, 0, tzinfo=UTC),
        "created_by_user_id": 42, "ended_at": None, "end_reason": None,
    }
    row.update(extra)
    return row


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.get_active = AsyncMock(return_value=None)
    repo.replace = AsyncMock(return_value=(None, _row()))
    repo.cancel = AsyncMock(return_value=_row(ended_at=datetime.now(UTC), end_reason="cancelled"))
    repo.list_history = AsyncMock(return_value=([_row()], 1))
    repo.count_affected = AsyncMock(return_value=12)
    repo.get_selection = AsyncMock(return_value=([], []))
    repo.list_category_options = AsyncMock(return_value=[])
    repo.foreign_product_ids = AsyncMock(return_value=[])
    repo.uncategorized_product_ids = AsyncMock(return_value=[])
    repo.missing_category_ids = AsyncMock(return_value=[])
    return repo


@pytest.fixture
def service(repo, monkeypatch):
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=7)
    monkeypatch.setattr(module, "record_user_activity", AsyncMock())
    return CompanyDiscountService(MagicMock(), repo, company_repo)


def _body(percent: int = 10, scope: str = "all", days: int = 5) -> CompanyDiscountSet:
    today = datetime.now(MSK).date()
    return CompanyDiscountSet(percent=percent, scope=scope, ends_on=today + timedelta(days=days))


def test_discount_lasts_through_the_chosen_day_in_moscow():
    ends = ends_at_for(date(2026, 10, 20))
    assert ends == datetime(2026, 10, 21, 0, 0, tzinfo=MSK)


@pytest.mark.asyncio
async def test_only_a_company_may_touch_discounts(service):
    with pytest.raises(HTTPException) as exc:
        await service.get_current({"id": 8, "user_type": "specialist"})
    assert exc.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("percent", [0, 100, -5])
async def test_percent_out_of_range_is_400(service, percent):
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, _body(percent=percent))
    assert exc.value.status_code == 400
    assert "от 1 до 99" in exc.value.detail


@pytest.mark.asyncio
async def test_unknown_scope_is_400(service):
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, _body(scope="some"))
    assert exc.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize("days", [-1, 366])
async def test_deadline_must_be_today_or_later_and_within_a_year(service, days):
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, _body(days=days))
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_today_is_a_valid_deadline(service, repo):
    await service.set(COMPANY, _body(days=0))
    repo.replace.assert_awaited_once()


@pytest.mark.asyncio
async def test_set_stores_and_logs_creation(service, repo):
    body = _body()
    result = await service.set(COMPANY, body)

    repo.replace.assert_awaited_once_with(
        7, 10, "all", ends_at_for(body.ends_on), 42, exclude_on_sale=False, category_ids=[], product_ids=[]
    )
    kwargs = module.record_user_activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.CREATED
    assert kwargs["entity_type"] == ActivityEntity.COMPANY_DISCOUNT
    assert kwargs["company_id"] == 7
    assert kwargs["metadata"]["changes"]["percent"] == [None, 10]
    assert result.discount.percent == 10
    assert result.products_affected == 12


@pytest.mark.asyncio
async def test_changing_a_discount_logs_before_and_after(service, repo):
    repo.replace.return_value = (_row(1, percent=10), _row(2, percent=15))
    await service.set(COMPANY, _body(percent=15))

    kwargs = module.record_user_activity.await_args.kwargs
    assert kwargs["action"] == ActivityAction.UPDATED
    assert kwargs["metadata"]["changes"]["percent"] == [10, 15]


@pytest.mark.asyncio
async def test_overdue_previous_is_an_expiry_and_a_new_discount(service, repo):
    # Срок прежней вышел, а проход её ещё не закрыл: для человека это новая
    # скидка, а не правка старой.
    repo.replace.return_value = (_row(1, end_reason="expired"), _row(2, percent=15))
    await service.set(COMPANY, _body(percent=15))

    expiry, created = (call.kwargs for call in module.record_user_activity.await_args_list)
    assert expiry["actor_label"] == "discount-expiry"
    assert expiry["entity_id"] == 1
    assert created["action"] == ActivityAction.CREATED
    assert created["metadata"]["changes"]["percent"] == [None, 15]


@pytest.mark.asyncio
async def test_two_simultaneous_saves_answer_409(service, repo):
    repo.replace.side_effect = asyncpg.UniqueViolationError("uq_company_discounts_active")
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, _body())
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_cancel_without_a_discount_is_404(service, repo):
    repo.cancel.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.cancel(COMPANY)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_cancel_logs(service):
    await service.cancel(COMPANY)

    assert module.record_user_activity.await_args.kwargs["action"] == ActivityAction.DELETED


@pytest.mark.asyncio
async def test_current_without_discount_is_null_and_zero(service, repo):
    result = await service.get_current(COMPANY)

    assert result.discount is None
    assert result.products_affected == 0
    repo.count_affected.assert_not_awaited()


@pytest.mark.asyncio
async def test_response_names_the_day_the_company_chose(service, repo):
    repo.get_active.return_value = _row()
    result = await service.get_current(COMPANY)
    # ends_at 2026-10-20 21:00 UTC — полночь 21 октября по Москве: последний день — 20-е.
    assert result.discount.ends_on == date(2026, 10, 20)


@pytest.mark.asyncio
async def test_discount_without_a_deadline_is_stored_with_no_end(service, repo):
    repo.replace.return_value = (None, _row(ends_at=None))
    result = await service.set(COMPANY, CompanyDiscountSet(percent=10, scope="all"))

    repo.replace.assert_awaited_once_with(
        7, 10, "all", None, 42, exclude_on_sale=False, category_ids=[], product_ids=[]
    )
    assert result.discount.ends_at is None
    assert result.discount.ends_on is None


def test_regular_scope_maps_to_all_with_exclude():
    # Старый фронт шлёт «regular» — это охват «все» без акционных.
    body = CompanyDiscountSet(percent=10, scope="regular")
    assert body.scope == "all"
    assert body.exclude_on_sale is True


@pytest.mark.asyncio
async def test_selected_requires_items(service, repo):
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, CompanyDiscountSet(percent=10, scope="selected"))
    assert exc.value.status_code == 422
    assert exc.value.detail == "Выберите категории или товары"
    repo.replace.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "count", "detail"),
    [
        ("category_ids", 101, "Слишком много категорий"),
        ("product_ids", 1001, "Слишком много товаров — выберите категорию"),
    ],
)
async def test_selection_limits(service, repo, field, count, detail):
    body = CompanyDiscountSet(percent=10, scope="selected", **{field: list(range(1, count + 1))})
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, body)
    assert exc.value.status_code == 422
    assert exc.value.detail == detail
    repo.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_selection_at_the_limit_is_accepted(service, repo):
    body = CompanyDiscountSet(
        percent=10, scope="selected", category_ids=list(range(1, 101)), product_ids=list(range(1, 1001))
    )
    await service.set(COMPANY, body)
    repo.replace.assert_awaited_once()


@pytest.mark.asyncio
async def test_foreign_product_rejected(service, repo):
    repo.foreign_product_ids.return_value = [55, 56]
    body = CompanyDiscountSet(percent=10, scope="selected", product_ids=[5, 55, 56])
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, body)
    assert exc.value.status_code == 422
    assert exc.value.detail == "Товары не найдены: 55, 56"
    repo.foreign_product_ids.assert_awaited_once_with(7, [5, 55, 56])
    repo.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_product_without_category_rejected(service, repo):
    # Без раздела товар не выходит на витрину: купить его нельзя, выбирать незачем.
    repo.uncategorized_product_ids.return_value = [56]
    body = CompanyDiscountSet(percent=10, scope="selected", product_ids=[5, 56])
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, body)
    assert exc.value.status_code == 422
    assert exc.value.detail == "Товары без раздела нельзя выбрать: 56"
    repo.uncategorized_product_ids.assert_awaited_once_with(7, [5, 56])
    repo.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_category_rejected(service, repo):
    repo.missing_category_ids.return_value = [900]
    body = CompanyDiscountSet(percent=10, scope="selected", category_ids=[3, 900])
    with pytest.raises(HTTPException) as exc:
        await service.set(COMPANY, body)
    assert exc.value.status_code == 422
    assert exc.value.detail == "Категории не найдены: 900"
    repo.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_selected_stores_deduplicated_selection(service, repo):
    repo.replace.return_value = (None, _row(scope="selected", exclude_on_sale=True))
    body = CompanyDiscountSet(
        percent=10, scope="selected", exclude_on_sale=True, category_ids=[3, 3, 4], product_ids=[9, 9]
    )
    await service.set(COMPANY, body)

    assert repo.replace.await_args.kwargs == {
        "exclude_on_sale": True, "category_ids": [3, 4], "product_ids": [9],
    }
    metadata = module.record_user_activity.await_args.kwargs["metadata"]
    assert metadata["changes"]["categories_count"] == [None, 2]
    assert metadata["changes"]["products_count"] == [None, 1]
    assert metadata["changes"]["exclude_on_sale"] == [None, True]


@pytest.mark.asyncio
async def test_scope_all_ignores_lists(service, repo):
    body = CompanyDiscountSet(percent=10, scope="all", category_ids=[3], product_ids=[9])
    await service.set(COMPANY, body)

    kwargs = repo.replace.await_args.kwargs
    assert kwargs["category_ids"] == [] and kwargs["product_ids"] == []
    repo.foreign_product_ids.assert_not_awaited()
    repo.missing_category_ids.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_current_returns_selection_and_options(service, repo):
    repo.get_active.return_value = _row(scope="selected", exclude_on_sale=True)
    repo.get_selection.return_value = (
        [{"id": 3, "name": "Плитка"}],
        [{"id": 9, "name": "Кран", "sku": "K-1", "on_sale": True}],
    )
    repo.list_category_options.return_value = [
        {"id": 1, "name": "Отделка", "parent_id": None, "products_count": 5},
        {"id": 3, "name": "Плитка", "parent_id": 1, "products_count": 5},
    ]
    result = await service.get_current(COMPANY)

    repo.get_selection.assert_awaited_once_with(2)
    repo.list_category_options.assert_awaited_once_with(7)
    assert result.discount.exclude_on_sale is True
    assert [(c.id, c.name) for c in result.discount.categories] == [(3, "Плитка")]
    assert result.discount.products[0].sku == "K-1"
    assert result.discount.products[0].on_sale is True
    assert [(o.id, o.parent_id, o.products_count) for o in result.category_options] == [(1, None, 5), (3, 1, 5)]


@pytest.mark.asyncio
async def test_options_are_returned_without_a_discount(service, repo):
    repo.list_category_options.return_value = [
        {"id": 1, "name": "Отделка", "parent_id": None, "products_count": 5},
    ]
    result = await service.get_current(COMPANY)

    assert result.discount is None
    assert len(result.category_options) == 1


@pytest.mark.asyncio
async def test_set_for_writes_owner_company_and_given_actor(service, repo):
    await service.set_for(77, _body(), actor_user_id=1)

    assert repo.replace.await_args.args[0] == 77
    assert repo.replace.await_args.args[4] == 1
    assert module.record_user_activity.await_args.kwargs["company_id"] == 77


@pytest.mark.asyncio
async def test_require_company_404(service, repo):
    repo.company_exists = AsyncMock(return_value=False)
    with pytest.raises(HTTPException) as exc:
        await service.require_company(404)
    assert exc.value.status_code == 404
    assert exc.value.detail == "Компания не найдена"
