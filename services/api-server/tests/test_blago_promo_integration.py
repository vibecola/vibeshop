"""Живая проверка промокода БЛАГО: охват скидки считается функцией в базе.

Всё в одной транзакции с откатом; миграции 200 и 201 применяются внутри неё,
если их ещё нет. Берётся существующая группа локальной базы, категории и товары
создаются тут же и откатываются вместе со всем.
"""

import itertools
import json
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from app.config import settings
from app.database import init_db

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"
_MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_M200 = _MIGRATIONS / "200_company_discounts.sql"
_M201 = _MIGRATIONS / "201_blago_promo.sql"
_seq = itertools.count(1)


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
            await c.execute(_M200.read_text(encoding="utf-8"))
        if not await c.fetchval("SELECT to_regclass('mydb.company_discount_products') IS NOT NULL"):
            await c.execute(_M201.read_text(encoding="utf-8"))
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


async def _category(conn, parent_id: int | None = None) -> int:
    n = next(_seq)
    return await conn.fetchval(
        "INSERT INTO mydb.categories (name, slug, parent_id, image_url) "
        "VALUES ($1, $2, $3, '') RETURNING id",
        f"promo-test-{n}", f"promo-test-slug-{n}-{id(conn)}", parent_id,
    )


async def _product(conn, group_id: int, category_id: int | None, price="5000.00", old_price=None) -> int:
    await conn.execute("UPDATE mydb.productgroup SET category_id = $2 WHERE id = $1", group_id, category_id)
    return await conn.fetchval(
        "INSERT INTO mydb.products (group_id, sku, name, price, old_price) "
        "VALUES ($1, $2, 'promo test', $3::numeric, $4::numeric) RETURNING id",
        group_id, f"promo-sku-{next(_seq)}-{id(conn)}", price, old_price,
    )


async def _discount(conn, company_id: int, percent=10, scope="all", exclude_on_sale=False,
                    ends="now() + interval '1 day'", categories=(), products=()) -> int:
    did = await conn.fetchval(
        f"INSERT INTO mydb.company_discounts (company_id, percent, scope, exclude_on_sale, ends_at) "
        f"VALUES ($1, $2, $3, $4, {ends}) RETURNING id",
        company_id, percent, scope, exclude_on_sale,
    )
    for c in categories:
        await conn.execute(
            "INSERT INTO mydb.company_discount_categories (discount_id, category_id) VALUES ($1, $2)", did, c
        )
    for p in products:
        await conn.execute(
            "INSERT INTO mydb.company_discount_products (discount_id, product_id) VALUES ($1, $2)", did, p
        )
    return did


async def _promo(conn, product_id: int, group_id: int, price, old_price=None) -> dict | None:
    raw = await conn.fetchval(
        "SELECT mydb.product_blago_promo($1, $2, $3::numeric, $4::numeric)",
        product_id, group_id, price, old_price,
    )
    return json.loads(raw) if isinstance(raw, str) else raw


async def test_scope_all_applies(conn, group):
    pid = await _product(conn, group["id"], None)
    await _discount(conn, group["company_id"], 10)
    got = await _promo(conn, pid, group["id"], "5000.00")
    assert got["price"] == "4500.00"
    assert got["code"] == "БЛАГО"
    assert got["percent"] == 10


async def test_selected_category_includes_subcategory(conn, group):
    parent = await _category(conn)
    child = await _category(conn, parent)
    pid = await _product(conn, group["id"], child)
    await _discount(conn, group["company_id"], scope="selected", categories=[parent])
    assert await _promo(conn, pid, group["id"], "5000.00") is not None


async def test_selected_category_resolves_merge(conn, group):
    source = await _category(conn)
    target = await _category(conn)
    await conn.execute(
        "INSERT INTO mydb.category_merges (source_id, target_id, performed_by, status) "
        "VALUES ($1, $2, 'test', 'active')",
        source, target,
    )
    await conn.execute("DELETE FROM mydb.categories WHERE id = $1", source)
    pid = await _product(conn, group["id"], target)
    await _discount(conn, group["company_id"], scope="selected", categories=[source])
    assert await _promo(conn, pid, group["id"], "5000.00") is not None


async def test_unselected_product_out_of_scope(conn, group):
    picked = await _category(conn)
    other = await _category(conn)
    pid = await _product(conn, group["id"], other)
    await _discount(conn, group["company_id"], scope="selected", categories=[picked])
    assert await _promo(conn, pid, group["id"], "5000.00") is None


async def test_exclude_on_sale_skips_category_pick(conn, group):
    cat = await _category(conn)
    pid = await _product(conn, group["id"], cat, price="8000.00", old_price="10000.00")
    await _discount(conn, group["company_id"], scope="selected", exclude_on_sale=True, categories=[cat])
    assert await _promo(conn, pid, group["id"], "8000.00", "10000.00") is None


async def test_explicit_pick_beats_exclude_on_sale(conn, group):
    cat = await _category(conn)
    pid = await _product(conn, group["id"], cat, price="8000.00", old_price="10000.00")
    await _discount(
        conn, group["company_id"], scope="selected", exclude_on_sale=True, categories=[cat], products=[pid]
    )
    got = await _promo(conn, pid, group["id"], "8000.00", "10000.00")
    assert got is not None
    assert got["price"] == "7200.00"


async def test_expired_by_ends_at_returns_null(conn, group):
    pid = await _product(conn, group["id"], None)
    await _discount(conn, group["company_id"], ends="now() - interval '1 minute'")
    assert await _promo(conn, pid, group["id"], "5000.00") is None


async def test_rounds_to_zero_returns_null(conn, group):
    pid = await _product(conn, group["id"], None, price="0.40")
    await _discount(conn, group["company_id"], percent=99)
    assert await _promo(conn, pid, group["id"], "0.40") is None


async def test_regular_scope_rows_migrated(conn, group):
    # Состояние до 201: старый CHECK и строка 'regular'; миграция идемпотентна и применяется повторно.
    await conn.execute("ALTER TABLE mydb.company_discounts DROP CONSTRAINT IF EXISTS company_discounts_scope_check")
    did = await conn.fetchval(
        "INSERT INTO mydb.company_discounts (company_id, percent, scope) VALUES ($1, 10, 'regular') RETURNING id",
        group["company_id"],
    )
    await conn.execute(_M201.read_text(encoding="utf-8"))
    row = await conn.fetchrow("SELECT scope, exclude_on_sale FROM mydb.company_discounts WHERE id = $1", did)
    assert row["scope"] == "all"
    assert row["exclude_on_sale"] is True


# ── Счёт охвата в кабинете (Task 7) ─────────────────────────────────────────


async def _new_group(conn, company_id: int, category_id: int | None) -> int:
    return await conn.fetchval(
        "INSERT INTO mydb.productgroup (company_id, category_id) VALUES ($1, $2) RETURNING id",
        company_id, category_id,
    )


async def _plain_product(conn, group_id: int, price="5000.00", old_price=None, deleted=False) -> int:
    return await conn.fetchval(
        "INSERT INTO mydb.products (group_id, sku, name, price, old_price, deleted_at) "
        "VALUES ($1, $2, 'promo test', $3::numeric, $4::numeric, CASE WHEN $5 THEN now() END) RETURNING id",
        group_id, f"promo-sku-{next(_seq)}-{id(conn)}", price, old_price, deleted,
    )


async def _by_function(conn, company_id: int) -> int:
    return await conn.fetchval(
        """
        SELECT count(*)
        FROM mydb.products p
        JOIN mydb.productgroup pg ON pg.id = p.group_id
        WHERE pg.company_id = $1 AND p.deleted_at IS NULL AND pg.deleted_at IS NULL
          AND mydb.product_blago_promo(p.id, p.group_id, p.price, p.old_price) IS NOT NULL
        """,
        company_id,
    )


@pytest_asyncio.fixture
async def catalog(conn, group):
    """Компания с деревом: корень → (дочерняя, слитая), плюс посторонняя ветка."""
    company_id = group["company_id"]
    root = await _category(conn)
    child = await _category(conn, root)
    grandchild = await _category(conn, child)
    other = await _category(conn)
    merged_source = await _category(conn)
    merged_target = await _category(conn, root)
    await conn.execute(
        "INSERT INTO mydb.category_merges (source_id, target_id, performed_by, status) "
        "VALUES ($1, $2, 'test', 'active')",
        merged_source, merged_target,
    )
    await conn.execute("DELETE FROM mydb.categories WHERE id = $1", merged_source)

    g_child = await _new_group(conn, company_id, child)
    g_grand = await _new_group(conn, company_id, grandchild)
    g_other = await _new_group(conn, company_id, other)
    g_merged = await _new_group(conn, company_id, merged_target)
    products = {
        "child": await _plain_product(conn, g_child),
        "child_sale": await _plain_product(conn, g_child, "8000.00", "10000.00"),
        "grand": await _plain_product(conn, g_grand),
        "penny": await _plain_product(conn, g_grand, "0.40"),
        "deleted": await _plain_product(conn, g_grand, deleted=True),
        "other": await _plain_product(conn, g_other),
        "other_sale": await _plain_product(conn, g_other, "8000.00", "10000.00"),
        "merged": await _plain_product(conn, g_merged),
    }
    return {
        "company_id": company_id, "root": root, "child": child, "other": other,
        "merged_source": merged_source, "products": products,
    }


@pytest.mark.parametrize(
    ("scope", "exclude_on_sale", "percent", "pick_categories", "pick_products"),
    [
        ("all", False, 10, (), ()),
        ("all", True, 99, (), ()),
        ("selected", False, 10, ("child",), ()),
        ("selected", True, 10, ("root",), ("other_sale",)),
        ("selected", True, 99, ("merged_source",), ("child_sale", "penny")),
        ("selected", False, 10, (), ("other",)),
    ],
)
async def test_count_affected_matches_the_function(
    conn, catalog, scope, exclude_on_sale, percent, pick_categories, pick_products
):
    from app.repositories.company_discounts import CompanyDiscountRepository

    company_id = catalog["company_id"]
    await _discount(
        conn, company_id, percent=percent, scope=scope, exclude_on_sale=exclude_on_sale,
        categories=[catalog[name] for name in pick_categories],
        products=[catalog["products"][name] for name in pick_products],
    )
    expected = await _by_function(conn, company_id)
    assert expected > 0

    assert await CompanyDiscountRepository(conn).count_affected(company_id) == expected


async def test_count_affected_without_discount_is_zero(conn, catalog):
    from app.repositories.company_discounts import CompanyDiscountRepository

    assert await CompanyDiscountRepository(conn).count_affected(catalog["company_id"]) == 0


async def test_category_options_cover_ancestors_with_subtree_counts(conn, catalog):
    from app.repositories.company_discounts import CompanyDiscountRepository

    rows = await CompanyDiscountRepository(conn).list_category_options(catalog["company_id"])
    options = {row["id"]: row for row in rows}

    # Корень сам товаров не держит, но в нём дочерняя, внучатая и слитая ветки:
    # child 2 + grandchild 2 (удалённый не в счёт) + merged 1.
    assert options[catalog["root"]]["products_count"] == 5
    assert options[catalog["root"]]["parent_id"] is None
    assert options[catalog["child"]]["products_count"] == 4
    assert options[catalog["child"]]["parent_id"] == catalog["root"]
    assert options[catalog["other"]]["products_count"] == 2


async def test_selection_validation_queries(conn, catalog):
    from app.repositories.company_discounts import CompanyDiscountRepository

    repo = CompanyDiscountRepository(conn)
    products = catalog["products"]
    foreign = await repo.foreign_product_ids(
        catalog["company_id"], [products["child"], products["deleted"], 2_000_000_000]
    )
    assert sorted(foreign) == sorted([products["deleted"], 2_000_000_000])
    missing = await repo.missing_category_ids([catalog["root"], catalog["merged_source"], 2_000_000_000])
    assert missing == [2_000_000_000]


async def test_replace_and_get_selection_roundtrip(conn, catalog):
    from app.repositories.company_discounts import CompanyDiscountRepository

    # replace берёт соединение из пула; здесь пул — само соединение.
    class _Pool:
        def __init__(self, c):
            self._c = c

        def acquire(self):
            c = self._c

            class _Ctx:
                async def __aenter__(self):
                    return c

                async def __aexit__(self, *exc):
                    return False

            return _Ctx()

        def __getattr__(self, name):
            return getattr(self._c, name)

    repo = CompanyDiscountRepository(_Pool(conn))
    products = catalog["products"]
    _, created = await repo.replace(
        catalog["company_id"], 10, "selected", None, None,
        exclude_on_sale=True, category_ids=[catalog["merged_source"]], product_ids=[products["child_sale"]],
    )
    assert created["exclude_on_sale"] is True
    categories, picked = await repo.get_selection(created["id"])
    # Слитая категория показывается живой целью.
    assert [row["id"] for row in categories] != [catalog["merged_source"]]
    assert len(categories) == 1
    assert [(row["id"], row["on_sale"]) for row in picked] == [(products["child_sale"], True)]

    # Замена не трогает набор прежней строки и копирует новый в новую.
    _, second = await repo.replace(
        catalog["company_id"], 15, "all", None, None, exclude_on_sale=False, category_ids=[], product_ids=[],
    )
    assert await repo.get_selection(second["id"]) == ([], [])
    old_categories, old_products = await repo.get_selection(created["id"])
    assert len(old_categories) == 1 and len(old_products) == 1


async def _order(conn, company_id: int, promo_code: str | None, lines=(), load_test=False) -> int:
    """Заказ с позициями (цена до промо, цена, количество); None в цене до промо — строка без скидки."""
    sample = await conn.fetchrow("SELECT customer_id, type FROM orders.orders LIMIT 1")
    if sample is None:
        pytest.skip("в локальной базе нет заказов, не на что опереть покупателя")
    order_id = await conn.fetchval(
        "INSERT INTO orders.orders (customer_id, company_id, type, phone, promo_code, is_load_test) "
        "VALUES ($1, $2, $3, '+70000000000', $4, $5) RETURNING id",
        sample["customer_id"], company_id, sample["type"], promo_code, load_test,
    )
    for before, price, qty in lines:
        snapshot = {"name": "promo test"} if before is None else {"name": "promo test", "price_before_promo": before}
        await conn.execute(
            "INSERT INTO orders.order_items (order_id, quantity, unit_price, line_total, product_snapshot) "
            "VALUES ($1, $2::numeric, $3::numeric, $2::numeric * $3::numeric, $4::jsonb)",
            order_id, qty, price, snapshot,
        )
    return order_id


async def test_summary_counts_only_orders_the_promo_discounted(conn, group):
    from decimal import Decimal

    from app.repositories.company_discounts import CompanyDiscountRepository

    company_id = group["company_id"]
    did = await _discount(conn, company_id)
    # Код ввели, строки компании подешевели; дробное количество даёт доли копейки.
    await _order(conn, company_id, "БЛАГО", [("100.00", "89.99", "1.335"), (None, "50.00", "1")])
    # Код ввели в оформлении, но у этой компании ничего не подешевело.
    await _order(conn, company_id, "БЛАГО", [(None, "50.00", "1")])
    await _order(conn, company_id, None, [(None, "50.00", "1")])
    await _order(conn, company_id, "БЛАГО", [("100.00", "90.00", "1")], load_test=True)

    rows = await CompanyDiscountRepository(conn).summary("all", None, 500, 0)
    row = next(r for r in rows if r["id"] == did)
    assert row["orders_30d"] == 1
    # 10.01 × 1.335 = 13.36335 → до копеек.
    assert row["promo_discount_30d"] == Decimal("13.36")
