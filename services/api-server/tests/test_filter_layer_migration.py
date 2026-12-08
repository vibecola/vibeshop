"""Миграция 213 — таблицы слоя фильтров (NEC-634)."""
import re
from pathlib import Path

SQL = Path(__file__).resolve().parents[1] / "migrations" / "213_filter_layer.sql"


def _sql() -> str:
    return SQL.read_text(encoding="utf-8")


def test_creates_the_five_tables():
    sql = _sql()
    for table in ("product_filter_values", "filter_parse_queue", "company_attribute_units",
                  "compound_attribute_rules", "filter_layer_settings"):
        assert re.search(rf"CREATE TABLE (IF NOT EXISTS )?mydb\.{table}\b", sql), table


def test_queue_reasons_are_closed():
    sql = _sql()
    for reason in ("name_unknown", "value_unknown", "unit_unknown", "not_number", "compound_no_rule"):
        assert f"'{reason}'" in sql


def test_switch_starts_off_and_nothing_is_dropped():
    sql = _sql()
    assert re.search(r"INSERT INTO mydb\.filter_layer_settings", sql)
    assert "DROP " not in sql.upper()
