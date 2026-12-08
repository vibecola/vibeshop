"""SQL-level tests for soft-delete / resurrection in ProductRepository.

PG недоступен в CI без БД, поэтому проверяем построенный SQL через фейковые
pool/conn, перехватывающие текст запроса. Это фиксирует предикаты soft-delete
и воскрешения без реальной базы.
"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

from app.repositories.products import ProductRepository  # noqa: E402

pytestmark = pytest.mark.asyncio


class _FakePool:
    def __init__(self):
        self.fetch_sql = None
        self.fetchval_sql = None

    async def fetch(self, sql, *args):
        self.fetch_sql = sql
        return []

    async def fetchval(self, sql, *args):
        self.fetchval_sql = sql
        return 0


class _FakeConn:
    def __init__(self):
        self.execute_sql = []

    async def execute(self, sql, *args):
        self.execute_sql.append(sql)


async def test_delete_missing_products_is_soft_delete():
    pool = _FakePool()
    repo = ProductRepository(pool)

    await repo.delete_missing_products(7, ["A", "B"])

    sql = pool.fetch_sql
    assert "UPDATE mydb.products" in sql
    assert "deleted_at = now()" in sql
    assert "deleted_at IS NULL" in sql  # повторный вызов не трогает помеченные
    assert "RETURNING id, sku" in sql
    assert "DELETE FROM mydb.products" not in sql


async def test_count_deletable_excludes_already_deleted():
    pool = _FakePool()
    repo = ProductRepository(pool)

    await repo.count_deletable_products(7, ["A"])

    assert "deleted_at IS NULL" in pool.fetchval_sql


async def test_bulk_update_resurrects_deleted():
    conn = _FakeConn()
    repo = ProductRepository(_FakePool())

    item = SimpleNamespace(
        name="X", sku="A", price=10, description=None, is_custom=False,
        discount_percent=None, old_price=None, unit="шт", quantity=None,
        brand=None, about_product=None, equipment=None, warranty=None,
        extra_info=None,
    )
    await repo.bulk_update_import_products(conn, [(1, 2, item)])

    assert any("deleted_at = NULL" in sql for sql in conn.execute_sql)


async def test_single_upsert_update_resurrects_deleted():
    # UPDATE-ветка upsert_import_product снимает deleted_at (воскрешение)
    import inspect

    from app.repositories import products as products_mod

    src = inspect.getsource(products_mod.ProductRepository.upsert_import_product)
    assert "deleted_at=NULL" in src


def test_reading_queries_hide_soft_deleted():
    """Пользовательские чтения products фильтруют deleted_at IS NULL."""
    import inspect

    from app.repositories import products as products_mod

    repo = products_mod.ProductRepository
    for method in ("get_by_id", "get_by_product_group", "list_products", "get_siblings"):
        src = inspect.getsource(getattr(repo, method))
        assert "deleted_at IS NULL" in src, method


@pytest.mark.asyncio
async def test_delete_empty_groups_ignores_soft_deleted_products():
    """delete_empty_groups считает группу пустой только при отсутствии ЛЮБЫХ
    строк products. Группу с одними soft-deleted товарами трогать нельзя:
    её строки products всё ещё ссылаются на группу (триггер
    prevent_hard_delete_productgroup бросит исключение), а товары нужны для
    воскрешения. Поэтому в SQL-условии пустоты не должно быть фильтра по
    deleted_at."""

    class FakePool:
        def __init__(self):
            self.calls = []

        async def execute(self, query, *args):
            self.calls.append((query, args))
            return "DELETE 0"

    pool = FakePool()
    repo = ProductRepository(pool)

    await repo.delete_empty_groups(company_id=7)

    query, args = pool.calls[0]
    assert args == (7,)
    # В самом SQL-запросе (после докстринга) нет фильтра по deleted_at.
    sql = query[query.index("DELETE FROM") :]
    assert "deleted_at" not in sql


def _delete_pool(execute):
    conn = MagicMock()
    conn.execute = AsyncMock(side_effect=execute)
    conn.transaction.return_value.__aenter__ = AsyncMock(return_value=None)
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool, conn


@pytest.mark.asyncio
async def test_delete_is_physical_when_nothing_refers_to_product():
    pool, conn = _delete_pool(["DELETE 1"])
    assert await ProductRepository(pool).delete(7) is True
    assert conn.execute.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("refusal", [asyncpg.ForeignKeyViolationError, asyncpg.RestrictViolationError])
async def test_delete_falls_back_to_soft_when_offer_holds_product(refusal):
    pool, conn = _delete_pool([refusal("offer item"), "UPDATE 1"])
    assert await ProductRepository(pool).delete(7) is False
    sql, product_id = conn.execute.await_args.args
    assert product_id == 7
    # Штамп свой: со штампом аккаунта восстановление вернуло бы удалённый человеком товар.
    assert "deleted_at = now()" in sql and "COALESCE(deleted_at" not in sql
    # Артикул уходит в надгробие: кабинет может завести его снова, а фид не воскресит строку.
    assert "'#deleted-' || id" in sql and "left(sku, 100 - length(" in sql
    assert "WHEN sku IS NULL OR sku LIKE '%#deleted-' || id THEN sku" in sql
