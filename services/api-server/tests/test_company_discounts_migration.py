"""Миграция скидок компаний (NEC-612)."""

from pathlib import Path

SQL = Path("migrations/200_company_discounts.sql").read_text(encoding="utf-8")


def test_one_active_discount_per_company():
    assert "UNIQUE INDEX IF NOT EXISTS uq_company_discounts_active" in SQL
    assert "WHERE ended_at IS NULL" in SQL


def test_percent_and_scope_are_closed():
    assert "CHECK (percent BETWEEN 1 AND 99)" in SQL
    assert "CHECK (scope IN ('all', 'regular'))" in SQL
    assert "CHECK (end_reason IN ('expired', 'cancelled', 'replaced'))" in SQL


def test_formula_checks_time_and_scope_itself():
    body = SQL.split("FUNCTION mydb.product_company_discount", 1)[1]
    assert "cd.ends_at > now()" in body
    assert "cd.ended_at IS NULL" in body
    assert "p_price > 0" in body
    assert "p_old_price <= p_price" in body
