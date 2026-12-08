"""Миграция 162: цепочка refresh-токенов (token family) у сессии."""
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations" / "162_sessions_token_family.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_wrapped_in_transaction():
    """Шапка файла — комментарий, поэтому BEGIN ищем как строку, а не как начало."""
    sql = _sql().strip()
    assert "BEGIN;" in sql
    assert sql.endswith("COMMIT;")


def test_adds_family_column():
    sql = _sql()
    assert "ADD COLUMN IF NOT EXISTS family_id UUID" in sql


def test_every_existing_row_gets_its_own_family():
    """Общая цепочка на все старые строки означала бы прежнее поведение:
    первый же повторно предъявленный токен снял бы все сессии человека."""
    sql = _sql()
    assert "SET family_id = gen_random_uuid()" in sql
    assert "WHERE family_id IS NULL" in sql


def test_column_ends_up_not_null():
    """Строка без цепочки не отзывается ничем, кроме выхода из системы."""
    sql = _sql()
    assert "SET NOT NULL" in sql
    assert "SET DEFAULT gen_random_uuid()" in sql


def test_family_is_indexed():
    """По этой колонке идёт отзыв, а строк на человека копится по одной в час."""
    sql = _sql()
    assert "CREATE INDEX IF NOT EXISTS" in sql
    assert "family_id" in sql.split("CREATE INDEX IF NOT EXISTS")[1]
