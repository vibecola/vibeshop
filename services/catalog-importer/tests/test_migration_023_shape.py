"""Форма миграции 023: правила источника (NEC-547)."""

from pathlib import Path

_SQL = (
    Path(__file__).resolve().parents[1] / "migrations" / "023_feed_source_rules.sql"
).read_text(encoding="utf-8")


def test_adds_rules_to_feed_sources() -> None:
    assert "ADD COLUMN IF NOT EXISTS rules JSONB" in _SQL


def test_rules_default_to_empty_object_not_null() -> None:
    """Пустой объект, а не NULL: «правил нет» и «правила не читали» — одно и то же,
    и код не должен различать два способа сказать «ничего особенного»."""
    assert "DEFAULT '{}'::jsonb" in _SQL
    assert "NOT NULL" in _SQL
