"""SQL репозитория скидок компаний (NEC-612)."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.company_discounts import CompanyDiscountRepository

ENDS = datetime(2026, 10, 20, 21, 0, tzinfo=UTC)


def _pool(conn=None) -> MagicMock:
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchval = AsyncMock(return_value=0)

    @asynccontextmanager
    async def acquire():
        yield conn

    pool.acquire = acquire
    return pool


def _conn(previous=None, created=None) -> MagicMock:
    conn = MagicMock()
    conn.fetchrow = AsyncMock(side_effect=[previous, created or {"id": 2}])
    conn.execute = AsyncMock()

    @asynccontextmanager
    async def transaction():
        yield

    conn.transaction = transaction
    return conn


@pytest.mark.asyncio
async def test_active_means_open_and_not_past_its_deadline():
    pool = _pool()
    await CompanyDiscountRepository(pool).get_active(7)

    sql, *args = pool.fetchrow.await_args.args
    assert "ended_at IS NULL" in sql
    assert "ends_at > now()" in sql
    assert args == [7]


@pytest.mark.asyncio
async def test_replace_closes_the_current_row_and_inserts_a_new_one():
    conn = _conn(
        previous={"id": 1, "percent": 10, "end_reason": "replaced"},
        created={"id": 2, "percent": 15},
    )
    previous, created = await CompanyDiscountRepository(_pool(conn)).replace(
        7, 15, "all", ENDS, 42, exclude_on_sale=False, category_ids=[], product_ids=[]
    )

    close_sql, *close_args = conn.fetchrow.await_args_list[0].args
    insert_sql, *insert_args = conn.fetchrow.await_args_list[1].args
    assert "UPDATE mydb.company_discounts" in close_sql
    # Просроченная, но ещё не закрытая проходом строка — это истечение, не замена.
    assert "CASE WHEN ends_at <= now() THEN 'expired' ELSE 'replaced' END" in close_sql
    assert close_args == [7]
    assert "INSERT INTO mydb.company_discounts" in insert_sql
    assert insert_args == [7, 15, "all", ENDS, 42, False]
    # Пустой набор — никаких вставок в таблицы выбора.
    conn.execute.assert_not_awaited()
    assert previous["id"] == 1
    assert created["id"] == 2


@pytest.mark.asyncio
async def test_overdue_row_closed_on_replace_is_returned_for_the_index_mark():
    # Строку надо отметить отражённой в поиске; «прежней скидкой» её не
    # считает уже сервис.
    conn = _conn(previous={"id": 1, "percent": 10, "end_reason": "expired"})
    previous, _ = await CompanyDiscountRepository(_pool(conn)).replace(
        7, 15, "all", ENDS, 42, exclude_on_sale=False, category_ids=[], product_ids=[]
    )

    assert previous["end_reason"] == "expired"


@pytest.mark.asyncio
async def test_cancel_touches_only_a_live_discount():
    pool = _pool()
    await CompanyDiscountRepository(pool).cancel(7)

    sql, *args = pool.fetchrow.await_args.args
    assert "end_reason = 'cancelled'" in sql
    assert "ended_at IS NULL" in sql
    assert "ends_at > now()" in sql
    assert args == [7]


@pytest.mark.asyncio
async def test_expire_due_closes_every_overdue_row_in_one_statement():
    pool = _pool()
    await CompanyDiscountRepository(pool).expire_due()

    sql = pool.fetch.await_args.args[0]
    assert "end_reason = 'expired'" in sql
    assert "ended_at IS NULL AND ends_at <= now()" in sql
    assert "RETURNING" in sql


@pytest.mark.asyncio
async def test_affected_count_is_set_based():
    # Функция на каждую строку каталога в 60 тысяч товаров — это 60 тысяч
    # обходов предков; счёт идёт одним проходом по поддеревьям выбора.
    pool = _pool()
    await CompanyDiscountRepository(pool).count_affected(7)

    sql = pool.fetchval.await_args.args[0]
    assert "product_blago_promo" not in sql
    assert "product_company_discount" not in sql
    assert "mydb.live_category_id" in sql
    assert "WITH RECURSIVE" in sql
    assert "p.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_replace_copies_selection_into_new_row():
    conn = _conn(created={"id": 12, "percent": 15})
    await CompanyDiscountRepository(_pool(conn)).replace(
        7, 15, "selected", ENDS, 42, exclude_on_sale=True, category_ids=[3, 4], product_ids=[9]
    )

    insert_args = conn.fetchrow.await_args_list[1].args[1:]
    assert insert_args == (7, 15, "selected", ENDS, 42, True)
    calls = [c.args for c in conn.execute.await_args_list]
    assert len(calls) == 2
    categories_sql, *categories_args = calls[0]
    products_sql, *products_args = calls[1]
    assert "INSERT INTO mydb.company_discount_categories" in categories_sql
    assert categories_args == [12, [3, 4]]
    assert "INSERT INTO mydb.company_discount_products" in products_sql
    assert products_args == [12, [9]]


@pytest.mark.asyncio
async def test_foreign_product_ids_checks_owner_and_deletion():
    pool = _pool()
    pool.fetch.return_value = [{"id": 55}]
    result = await CompanyDiscountRepository(pool).foreign_product_ids(7, [5, 55])

    sql, *args = pool.fetch.await_args.args
    assert "pg.company_id = $1" in sql
    assert "p.deleted_at IS NULL" in sql
    assert args == [7, [5, 55]]
    assert result == [55]


@pytest.mark.asyncio
async def test_missing_category_ids_resolves_merges():
    pool = _pool()
    pool.fetch.return_value = [{"id": 900}]
    result = await CompanyDiscountRepository(pool).missing_category_ids([3, 900])

    sql, *args = pool.fetch.await_args.args
    assert "mydb.live_category_id" in sql
    assert args == [[3, 900]]
    assert result == [900]


@pytest.mark.asyncio
async def test_category_options_is_one_recursive_query():
    pool = _pool()
    await CompanyDiscountRepository(pool).list_category_options(7)

    pool.fetch.assert_awaited_once()
    sql, *args = pool.fetch.await_args.args
    assert "WITH RECURSIVE" in sql
    # Акционные считаются тем же проходом: под флажком раздел их не даёт.
    assert "p.old_price > p.price" in sql
    assert "AS on_sale_count" in sql
    assert args == [7]


@pytest.mark.asyncio
async def test_uncategorized_product_ids_checks_group_category():
    pool = _pool()
    pool.fetch.return_value = [{"id": 56}]
    result = await CompanyDiscountRepository(pool).uncategorized_product_ids(7, [5, 56])

    sql, *args = pool.fetch.await_args.args
    assert "pg.category_id IS NULL" in sql
    assert "pg.company_id = $1" in sql
    assert args == [7, [5, 56]]
    assert result == [56]


@pytest.mark.asyncio
async def test_discount_without_a_deadline_counts_as_active():
    pool = _pool()
    repo = CompanyDiscountRepository(pool)
    await repo.get_active(7)
    await repo.cancel(7)

    for call in pool.fetchrow.await_args_list:
        assert "(ends_at IS NULL OR ends_at > now())" in call.args[0]
