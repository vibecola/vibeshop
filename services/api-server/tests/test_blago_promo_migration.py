"""Миграция промокода БЛАГО."""

from pathlib import Path

SQL = Path("migrations/201_blago_promo.sql").read_text(encoding="utf-8")


def test_adds_exclude_on_sale():
    assert "ADD COLUMN IF NOT EXISTS exclude_on_sale boolean NOT NULL DEFAULT false" in SQL
    assert "CHECK (scope IN ('all', 'selected'))" in SQL


def test_selection_tables_cascade_from_discount():
    for table in ("company_discount_categories", "company_discount_products"):
        ddl = SQL.split(f"mydb.{table} (", 1)[1].split(");", 1)[0]
        assert "REFERENCES mydb.company_discounts(id) ON DELETE CASCADE" in ddl
        assert "PRIMARY KEY (discount_id," in ddl


def test_category_selection_has_no_fk_to_categories():
    ddl = SQL.split("mydb.company_discount_categories (", 1)[1].split(");", 1)[0]
    assert "REFERENCES mydb.categories" not in ddl


def test_orders_promo_code_column():
    assert "ALTER TABLE orders.orders ADD COLUMN IF NOT EXISTS promo_code text" in SQL


def test_old_function_untouched():
    code = "\n".join(line for line in SQL.splitlines() if not line.lstrip().startswith("--"))
    assert "product_company_discount" not in code


def test_regular_rows_converted():
    update = "UPDATE mydb.company_discounts\n   SET scope = 'all', exclude_on_sale = true\n WHERE scope = 'regular'"
    assert update in SQL
    assert SQL.index(update) < SQL.index("CHECK (scope IN ('all', 'selected'))")


def test_parallel_safe_function_calls_only_parallel_safe_helpers():
    # product_blago_promo помечена PARALLEL SAFE и зовёт live_category_id,
    # объявленную в 168 без метки, то есть PARALLEL UNSAFE.
    assert "ALTER FUNCTION mydb.live_category_id(integer) PARALLEL SAFE;" in SQL
    assert SQL.index("ALTER FUNCTION mydb.live_category_id") < SQL.index("FUNCTION mydb.product_blago_promo")


def test_live_selected_category_matched_by_key():
    # Живая выбранная категория сравнивается по ключу, через цепочку
    # объединений резолвится только мёртвая.
    body = SQL.split("FUNCTION mydb.product_blago_promo", 1)[1]
    assert "dc.category_id = anc.id" in body
    assert "mydb.live_category_id(dc.category_id) = anc.id" not in body
