"""Админский раздел «Заказы»: отбор, сводка и то, что раздел ничего не пишет.

Три вещи, которые проверяются здесь и нигде больше:

* **отбор собирается с правильными номерами параметров.** Условие строится
  строкой, и сдвинутый на единицу `$n` в asyncpg не ошибка синтаксиса, а чужое
  значение в чужом сравнении;
* **нагрузочные заказы по умолчанию не считаются.** Прогон k6 создаёт настоящие
  заказы (миграция 155), и без этого условия он читался бы как всплеск продаж;
* **доля, которую не из чего посчитать, приезжает `null`.** То же правило, что
  на аналитике: ноль на этом месте означал бы «считали, вышло ноль».
"""
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.repositories.admin_orders import AdminOrdersRepository
from app.routers.admin_orders import _parse_dt, get_admin_orders_service
from app.services.admin_orders import AdminOrdersService, _round_money
from app.utils.admin_auth import require_admin
from tests.route_list import flat_routes

ADMIN = {"id": 7, "user_type": "admin"}


# --- Отбор ---


def build_where(**filters) -> tuple[str, list]:
    params: list = []
    where = AdminOrdersRepository._where(filters, params)
    return where, params


def test_load_test_orders_are_excluded_by_default():
    where, _ = build_where()
    assert "o.is_load_test = FALSE" in where


def test_load_test_orders_can_be_asked_for():
    where, _ = build_where(include_test=True)
    assert "is_load_test" not in where


def test_deleted_orders_are_never_shown():
    for filters in ({}, {"include_test": True}, {"status": "new"}):
        where, _ = build_where(**filters)
        assert "o.deleted_at IS NULL" in where


def test_search_numbers_its_parameters_in_order():
    """Шесть сравнений поиска идут подряд: $1..$6 и ровно столько значений."""
    where, params = build_where(q="Иван")
    for index in range(1, 7):
        assert f"${index}" in where
    assert len(params) == 6
    assert params[0] == "%Иван%"


def test_search_normalizes_the_phone_like_the_cabinet_does():
    """+79991234567 и 89991234567 обязаны находить один и тот же заказ."""
    _, plus = build_where(q="+79991234567")
    _, eight = build_where(q="89991234567")
    assert plus[1] == eight[1] == "%9991234567%"


def test_search_by_phone_is_not_limited_to_accepted_orders():
    """В кабинете телефон не ищет заказы в статусе `new`: номер закрыт до
    принятия. У админа такого барьера нет, иначе жалобу «заказ ушёл не туда»
    нельзя было бы найти по номеру."""
    where, _ = build_where(q="9991234567")
    assert "o.status != 'new'" not in where


def test_order_number_is_searched_as_a_number():
    _, with_hash = build_where(q="#1024")
    _, plain = build_where(q="1024")
    assert with_hash[4] == plain[4] == 1024


def test_a_bare_number_is_searched_as_both_numbers():
    """«7» — это и сквозной id, и номер внутри компании: жалоба приходит с
    номером, который видела компания, а лента подписывает строки id."""
    where, params = build_where(q="7")
    assert "o.company_order_number = $6::int" in where
    assert params[4] == params[5] == 7


def test_hash_means_id_and_numero_means_company_number():
    _, with_hash = build_where(q="#1024")
    _, with_numero = build_where(q="№7")
    assert (with_hash[4], with_hash[5]) == (1024, None)
    assert (with_numero[4], with_numero[5]) == (None, 7)


def test_a_company_number_past_int4_is_not_compared():
    """Колонка INT: число больше него уехало бы в запрос и уронило его."""
    _, params = build_where(q=str(2**31))
    assert params[4] == 2**31
    assert params[5] is None


def test_a_long_digit_string_is_a_phone_and_not_an_order_number():
    """Иначе набранный телефон уехал бы в сравнение с id и вышел за bigint."""
    _, params = build_where(q="7" * 20)
    assert params[4] is None


def test_words_are_not_an_order_number():
    _, params = build_where(q="Иван")
    assert params[4] is None


def test_active_and_finished_are_two_sides_of_one_filter():
    active, _ = build_where(active=True)
    finished, _ = build_where(active=False)
    assert "NOT IN ('completed', 'cancelled')" in active
    assert "IN ('completed', 'cancelled')" in finished


def test_callback_filter_tells_none_from_false():
    """`has_callback=false` — это «перезвон не назначен», а не «фильтра нет»."""
    assert "callback_scheduled_at IS NULL" in build_where(has_callback=False)[0]
    assert "callback_scheduled_at IS NOT NULL" in build_where(has_callback=True)[0]
    assert "callback_scheduled_at" not in build_where()[0]


def test_overdue_callback_asks_the_database_for_the_time():
    """Отсечку «просрочен» считает база: сводка считает её там же, и две
    отметки времени не должны расходиться на секунды."""
    where, params = build_where(overdue_callback=True)
    assert "callback_scheduled_at < NOW()" in where
    assert params == []


def test_overdue_callback_skips_finished_orders():
    """Перезвон, просроченный у выполненного заказа, уже никого не ждёт: плитка
    его не считает, и лента, куда она ведёт, не должна его показывать."""
    where, _ = build_where(overdue_callback=True)
    assert "NOT IN ('completed', 'cancelled')" in where


def test_stuck_takes_both_unanswered_statuses_and_the_day_cutoff():
    where, params = build_where(stuck=True)
    assert "o.status IN ('new', 'awaiting_call')" in where
    assert "make_interval(hours => 24)" in where
    assert params == []
    assert "awaiting_call" not in build_where()[0]


@pytest.mark.asyncio
async def test_tiles_count_exactly_what_their_filter_shows():
    """Счётчик плитки и отбор, куда она ведёт, — одно условие, а не два похожих."""
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={})
    pool.fetch = AsyncMock(return_value=[])
    await AdminOrdersRepository(pool).get_stats(days=30, include_test=False)
    totals_sql = pool.fetchrow.await_args_list[0].args[0]
    for flag in ("stuck", "overdue_callback"):
        condition = build_where(**{flag: True})[0].split(" AND ", 2)[-1]
        assert f"COUNT(*) FILTER (WHERE {condition})::int AS {flag}" in totals_sql


def test_every_filter_adds_its_own_parameter():
    where, params = build_where(
        status="new", type="delivery", company_id=5,
        date_from=datetime(2026, 9, 1, tzinfo=UTC), date_to=datetime(2026, 9, 30, tzinfo=UTC),
    )
    assert len(params) == 5
    assert params[:3] == ["new", "delivery", 5]
    assert "$5" in where


# --- Границы периода ---


def test_a_bare_date_from_the_date_input_is_accepted():
    """`<input type="date">` шлёт «2026-09-01»; 422 на это был бы отказ на
    ровном месте."""
    assert _parse_dt("2026-09-01") == datetime(2026, 9, 1, 0, 0)


def test_the_right_bound_covers_the_whole_last_day():
    """Иначе «по 19-е» теряло бы весь девятнадцатый день молча."""
    parsed = _parse_dt("2026-09-19", end_of_day=True)
    assert parsed.date() == datetime(2026, 9, 19).date()
    assert (parsed.hour, parsed.minute) == (23, 59)


def test_an_unparsable_bound_is_the_same_as_no_bound():
    assert _parse_dt("позавчера") is None
    assert _parse_dt("") is None
    assert _parse_dt(None) is None


# --- Правило «ноль — это не «не считали»» ---


def test_average_check_is_null_when_there_is_nothing_to_average():
    assert _round_money(None) is None


def test_average_check_is_rounded_to_kopecks():
    assert _round_money(Decimal("4200.5000000000000000")) == Decimal("4200.50")


def test_the_server_does_not_compute_the_growth_percentage():
    """Порог, ниже которого рост не показывают процентом, в проекте один и
    живёт на фронте (`components/analytics/delta.ts`). Посчитав долю здесь, мы
    завели бы второе правило про один и тот же рост."""
    from app.models.admin_orders import AdminOrdersPeriod

    assert "orders_delta" not in AdminOrdersPeriod.model_fields
    assert "orders_prev" in AdminOrdersPeriod.model_fields


def _stats_raw(**totals):
    base = {
        "orders": 0, "active": 0, "new": 0, "awaiting_call": 0, "in_work": 0,
        "completed": 0, "cancelled": 0, "stuck": 0, "overdue_callback": 0,
        "companies": 0, "customers": 0, "revenue": Decimal(0), "avg_check": None,
        "finished": 0,
    }
    base.update(totals)
    return {
        "totals": base,
        "period": {
            "orders": 0, "revenue": Decimal(0), "completed": 0, "cancelled": 0,
            "companies": 0, "customers": 0, "avg_check": None, "orders_prev": 0,
        },
        "by_status": {}, "by_type": {}, "daily": [], "top_companies": [],
    }


@pytest.mark.asyncio
async def test_cancel_rate_is_null_while_nothing_has_finished():
    """Заказ в работе ещё не выбрал, чем кончится: в знаменателе он занижал бы
    долю отмен, а ноль на её месте читался бы как «отмен не бывает»."""
    service = AdminOrdersService(MagicMock(), MagicMock())
    service.repo.get_stats = AsyncMock(return_value=_stats_raw(orders=3, active=3))
    stats = await service.get_stats(days=30, include_test=False)
    assert stats.totals.cancel_rate is None


@pytest.mark.asyncio
async def test_cancel_rate_counts_finished_orders_only():
    service = AdminOrdersService(MagicMock(), MagicMock())
    service.repo.get_stats = AsyncMock(
        return_value=_stats_raw(orders=10, active=6, completed=3, cancelled=1, finished=4)
    )
    stats = await service.get_stats(days=30, include_test=False)
    assert stats.totals.cancel_rate == 0.25


# --- Ручки ---


def override(service):
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[get_admin_orders_service] = lambda: service


def clear():
    app.dependency_overrides.pop(require_admin, None)
    app.dependency_overrides.pop(get_admin_orders_service, None)


async def call(path: str, **params):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path, params=params)


@pytest.mark.asyncio
async def test_list_passes_every_filter_through():
    service = MagicMock()
    service.list_orders = AsyncMock(
        return_value={"items": [], "total": 0, "page": 1, "page_size": 30, "pages": 1}
    )
    override(service)
    try:
        response = await call(
            "/api/admin/orders",
            q="Иван", status="new", type="delivery", company_id=5,
            active="true", has_callback="false", overdue_callback="true", stuck="true",
            date_from="2026-09-01", date_to="2026-09-19", sort="amount",
            page=2, page_size=10,
        )
    finally:
        clear()

    assert response.status_code == 200
    kwargs = service.list_orders.await_args.kwargs
    assert kwargs["sort"] == "amount"
    assert kwargs["page"] == 2 and kwargs["page_size"] == 10
    filters = kwargs["filters"]
    assert filters["q"] == "Иван"
    assert filters["status"] == "new"
    assert filters["type"] == "delivery"
    assert filters["company_id"] == 5
    assert filters["active"] is True
    assert filters["has_callback"] is False
    assert filters["overdue_callback"] is True
    assert filters["stuck"] is True
    assert filters["include_test"] is False
    assert filters["date_from"].day == 1
    # Правая граница — конец суток: «по 19-е» включает девятнадцатое.
    assert filters["date_to"].hour == 23


@pytest.mark.asyncio
async def test_companies_and_stats_are_not_read_as_an_order_number():
    """`/stats` и `/companies` объявлены до `/{order_id}`. Разъехавшись, они
    отвечали бы 422 на собственный адрес."""
    service = MagicMock()
    service.get_stats = AsyncMock(return_value={
        "totals": _stats_raw()["totals"] | {"cancel_rate": None, "avg_check": None},
        "period": {"days": 30, "orders": 0, "revenue": "0", "completed": 0, "cancelled": 0,
                   "companies": 0, "customers": 0, "avg_check": None, "orders_prev": 0},
        "by_status": {}, "by_type": {}, "daily": [], "top_companies": [],
        "generated_at": datetime.now(UTC),
    })
    service.list_companies = AsyncMock(return_value={"items": [], "total": 0})
    override(service)
    try:
        stats = await call("/api/admin/orders/stats", days=7)
        companies = await call("/api/admin/orders/companies", q="сан")
    finally:
        clear()

    assert stats.status_code == 200
    assert companies.status_code == 200
    assert service.get_stats.await_args.kwargs["days"] == 7
    assert service.list_companies.await_args.kwargs["q"] == "сан"


@pytest.mark.asyncio
async def test_the_section_does_not_write():
    """Статус, состав и сроки меняет компания: автор перехода пишется в историю
    заказа, и админская правка легла бы туда без автора."""
    methods = {
        (route.path, method)
        for route in flat_routes(app.routes)
        if route.path.startswith("/api/admin/orders")
        for method in route.methods
    }
    assert methods, "раздел не найден: проверять было нечего"
    assert {method for _, method in methods} <= {"GET", "HEAD", "OPTIONS"}
