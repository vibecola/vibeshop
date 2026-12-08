"""Миграция 161: счётчик попыток регистрации платежа (NEC-437)."""
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations" / "161_payments_register_attempt.sql"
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


def test_column_is_not_null_with_zero_default():
    """Новый платёж стартует с нуля: попытку занимает уже сама регистрация."""
    sql = _sql()
    assert "ADD COLUMN IF NOT EXISTS register_attempt INTEGER NOT NULL DEFAULT 0" in sql


def test_existing_rows_are_backfilled_to_one():
    """Ноль на старых строках вернул бы им прежний topup-<id> на повторе —
    то есть ровно ту ошибку, ради которой миграция и написана."""
    sql = _sql()
    assert "SET register_attempt = 1" in sql
    assert "WHERE register_attempt = 0" in sql
