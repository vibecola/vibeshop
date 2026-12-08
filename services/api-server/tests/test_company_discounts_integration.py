"""Живая проверка NEC-612: формула скидки компании считается в базе.

Всё в одной транзакции с откатом; миграция применяется внутри неё, если её ещё
нет. Берётся любая существующая группа товаров локальной базы — функции нужны
только её id и компания, строки товаров не создаются.
"""

import json
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from app.config import settings
from app.database import init_db

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"
_MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "200_company_discounts.sql"


def _secret(filename: str, fallback: str) -> str:
    path = _REPO_SECRETS / filename
    return path.read_text(encoding="utf-8").strip() if path.exists() else fallback


@pytest_asyncio.fixture
async def conn():
    try:
        c = await asyncpg.connect(
            host=settings.DB_HOST,
            port=settings.DB_PORT,
            user=_secret("db_user.txt", settings.DB_USER),
            password=_secret("db_password.txt", settings.DB_PASSWORD),
            database=_secret("db_name.txt", settings.DB_NAME),
        )
    except (OSError, asyncpg.PostgresError) as e:
        pytest.skip(f"нет локальной БД: {e}")
    await init_db(c)
    tx = c.transaction()
    await tx.start()
    try:
        if not await c.fetchval("SELECT to_regclass('mydb.company_discounts') IS NOT NULL"):
            await c.execute(_MIGRATION.read_text(encoding="utf-8"))
        yield c
    finally:
        await tx.rollback()
        await c.close()


@pytest_asyncio.fixture
async def group(conn):
    row = await conn.fetchrow(
        "SELECT id, company_id FROM mydb.productgroup WHERE company_id IS NOT NULL LIMIT 1"
    )
    if row is None:
        pytest.skip("в локальной базе нет групп товаров")
    await conn.execute(
        "UPDATE mydb.company_discounts SET ended_at = now(), end_reason = 'replaced' "
        "WHERE company_id = $1 AND ended_at IS NULL",
        row["company_id"],
    )
    return row


async def _discount(conn, company_id: int, percent: int, scope: str, ends: str = "now() + interval '1 day'") -> int:
    return await conn.fetchval(
        f"INSERT INTO mydb.company_discounts (company_id, percent, scope, ends_at) "
        f"VALUES ($1, $2, $3, {ends}) RETURNING id",
        company_id, percent, scope,
    )


async def _calc(conn, group_id: int, price, old_price=None) -> dict | None:
    raw = await conn.fetchval(
        "SELECT mydb.product_company_discount($1, $2::numeric, $3::numeric)",
        group_id, price, old_price,
    )
    # init_db ставит кодек jsonb — значение приходит словарём; без него строкой.
    return json.loads(raw) if isinstance(raw, str) else raw


async def test_regular_product_gets_percent_off(conn, group):
    discount_id = await _discount(conn, group["company_id"], 10, "all")
    got = await _calc(conn, group["id"], "5000.00")
    assert got["id"] == discount_id
    assert got["percent"] == 10
    assert got["price"] == "4500.00"


async def test_discount_stacks_on_a_sale_product_when_scope_is_all(conn, group):
    await _discount(conn, group["company_id"], 10, "all")
    assert (await _calc(conn, group["id"], "8000.00", "10000.00"))["price"] == "7200.00"


# Охват 'regular' миграция 201 перевела в 'all' + exclude_on_sale и запретила
# CHECK'ом: строку с ним больше не вставить. Пропуск акционных товаров теперь
# проверяет tests/test_blago_promo_integration.py на mydb.product_blago_promo.


async def test_rounding_to_kopecks(conn, group):
    await _discount(conn, group["company_id"], 33, "all")
    assert (await _calc(conn, group["id"], "12.50"))["price"] == "8.38"


async def test_product_without_price_gets_nothing(conn, group):
    await _discount(conn, group["company_id"], 10, "all")
    assert await _calc(conn, group["id"], None) is None
    assert await _calc(conn, group["id"], "0") is None


async def test_expired_but_not_yet_closed_discount_does_not_apply(conn, group):
    await _discount(conn, group["company_id"], 10, "all", ends="now() - interval '1 second'")
    assert await _calc(conn, group["id"], "5000.00") is None


async def test_closed_discount_does_not_apply(conn, group):
    discount_id = await _discount(conn, group["company_id"], 10, "all")
    await conn.execute(
        "UPDATE mydb.company_discounts SET ended_at = now(), end_reason = 'cancelled' WHERE id = $1",
        discount_id,
    )
    assert await _calc(conn, group["id"], "5000.00") is None


async def test_second_active_discount_is_refused(conn, group):
    await _discount(conn, group["company_id"], 10, "all")
    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await _discount(conn, group["company_id"], 20, "all")


async def test_price_is_never_rounded_down_to_free(conn, group):
    await _discount(conn, group["company_id"], 99, "all")
    # 0.40 × 1% = 0.004 → 0.00: товар не должен стать бесплатным с плашкой.
    assert await _calc(conn, group["id"], "0.40") is None
    assert (await _calc(conn, group["id"], "1.00"))["price"] == "0.01"
