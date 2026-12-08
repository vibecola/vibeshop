"""Миграция подписок на уведомления о заказах (NEC-456)."""

from pathlib import Path

MIGRATION = Path("migrations/174_push_subscriptions.sql")


def _table_sql() -> str:
    # Шапка-комментарий упоминает family_id и company_id, объясняя, почему их
    # нет; проверяем только само определение таблицы.
    return MIGRATION.read_text(encoding="utf-8").split("CREATE TABLE", 1)[1]


def test_subscription_is_keyed_by_browser_and_login():
    sql = _table_sql()
    assert "UNIQUE (endpoint, user_id)" in sql


def test_subscription_belongs_to_login_and_dies_with_it():
    sql = _table_sql()
    assert "REFERENCES mydb.users(id) ON DELETE CASCADE" in sql
    assert "company_id" not in sql


def test_subscription_is_not_bound_to_session():
    assert "family_id" not in _table_sql()
