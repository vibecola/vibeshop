"""Раскладка скидки компании в строке товара (NEC-612)."""

import json
from datetime import UTC, datetime
from decimal import Decimal

from app.repositories.company_discount_sql import COMPANY_DISCOUNT_SQL
from app.utils.company_discount import DISCOUNT_FIELDS, apply_company_discount

ENDS = int(datetime(2026, 10, 20, 21, 0, tzinfo=UTC).timestamp())
RAW = {"id": 3, "percent": 10, "ends_at": ENDS, "price": "4500.00"}


def test_sql_names_the_column_helper_reads():
    assert COMPANY_DISCOUNT_SQL.endswith("AS company_discount")
    assert "mydb.product_company_discount(p.group_id, p.price, p.old_price)" in COMPANY_DISCOUNT_SQL


def test_discount_replaces_price_and_keeps_the_original():
    row = apply_company_discount({"id": 1, "price": Decimal("5000.00"), "company_discount": RAW})
    assert row["price"] == Decimal("4500.00")
    assert row["price_before_company_discount"] == Decimal("5000.00")
    assert row["company_discount_percent"] == 10
    assert row["company_discount_id"] == 3
    assert row["company_discount_ends_at"] == datetime(2026, 10, 20, 21, 0, tzinfo=UTC)
    assert "company_discount" not in row


def test_jsonb_arrives_as_text_from_asyncpg():
    row = apply_company_discount({"price": Decimal("5000.00"), "company_discount": json.dumps(RAW)})
    assert row["price"] == Decimal("4500.00")


def test_no_discount_leaves_price_and_sets_fields_to_none():
    row = apply_company_discount({"price": Decimal("5000.00"), "company_discount": None})
    assert row["price"] == Decimal("5000.00")
    assert all(row[field] is None for field in DISCOUNT_FIELDS)
    assert "company_discount" not in row


def test_row_without_the_column_is_left_alone():
    # Старый вызывающий и моки существующих тестов колонку не выбирают.
    row = apply_company_discount({"price": None})
    assert row["price"] is None
    assert all(row[field] is None for field in DISCOUNT_FIELDS)


def test_source_row_is_not_mutated():
    source = {"price": Decimal("5000.00"), "company_discount": RAW}
    apply_company_discount(source)
    assert source["price"] == Decimal("5000.00")
    assert "company_discount" in source


def test_keep_price_leaves_the_companys_own_price_and_reports_the_discount():
    # Кабинет: форма правки товара сохранит то, что получила в price.
    row = apply_company_discount({"price": Decimal("5000.00"), "company_discount": RAW}, keep_price=True)
    assert row["price"] == Decimal("5000.00")
    assert row["price_before_company_discount"] is None
    assert row["company_discount_percent"] == 10
    assert row["company_discount_ends_at"] == datetime(2026, 10, 20, 21, 0, tzinfo=UTC)


def test_second_call_changes_nothing():
    # Строку раскладывает репозиторий, а сборщик ответа зовёт функцию ещё раз:
    # без колонки она обнулила бы поля, оставив сниженную цену.
    once = apply_company_discount({"price": Decimal("5000.00"), "company_discount": RAW})
    assert apply_company_discount(once) == once


def test_discount_without_a_deadline_still_lowers_the_price():
    # Бессрочная скидка: функция отдаёт ends_at null.
    raw = {"id": 3, "percent": 10, "ends_at": None, "price": "4500.00"}
    row = apply_company_discount({"price": Decimal("5000.00"), "company_discount": raw})
    assert row["price"] == Decimal("4500.00")
    assert row["company_discount_percent"] == 10
    assert row["company_discount_ends_at"] is None
