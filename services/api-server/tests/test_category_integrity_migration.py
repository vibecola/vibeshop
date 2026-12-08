"""Миграция 167 читается в CI, где живой базы нет.

Поведение проверяет `test_category_integrity_integration.py`, но он идёт под
маркером `integration` и в CI отбрасывается. Без этого файла правки в 167
доезжали бы до прода вообще без проверки: удалить `AND p.deleted_at IS NULL`
или `WHERE merged_into_id IS NULL` можно одной строкой, и оба раза накат
пройдёт молча, вернув ровно те две беды, ради которых миграция написана.
"""

from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "167_category_name_and_delete_rules.sql"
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


def test_trigger_counts_only_live_products():
    """Мягко удалённый товар категорию больше не держит."""
    sql = _sql()
    assert "CREATE OR REPLACE FUNCTION mydb.prevent_hard_delete_category()" in sql
    assert "AND p.deleted_at IS NULL" in sql


def test_trigger_still_blocks_on_live_products():
    """Правило ослаблено, а не снято: текст отказа остаётся на месте."""
    assert "RAISE EXCEPTION" in _sql()
    assert "в ней есть товары" in _sql()


def test_global_case_sensitive_unique_is_dropped():
    assert "DROP CONSTRAINT IF EXISTS unique_category_name" in _sql()


def test_new_index_is_case_folded_and_skips_tombstones():
    """Оба свойства обязательны: без lower() остаётся обход регистром,
    без WHERE надгробия продолжают держать имена."""
    sql = _sql()
    assert "CREATE UNIQUE INDEX IF NOT EXISTS uq_categories_name_lower" in sql
    assert "ON mydb.categories (lower(name))" in sql
    assert "WHERE merged_into_id IS NULL" in sql


def test_pending_suggestions_still_hold_their_names():
    """Предложение видно во вкладке «Предложенные» — его конфликт честный,
    и is_verified в условии индекса быть не должно."""
    sql = _sql()
    index_clause = sql[sql.index("CREATE UNIQUE INDEX") :]
    assert "is_verified" not in index_clause


def test_existing_duplicates_stop_the_migration():
    """Накат обязан отказать с перечислением, а не слить дубли молча."""
    sql = _sql()
    assert "Миграция 167 остановлена" in sql
    assert "HAVING count(*) > 1" in sql
    # Отказ идёт до подмены ограничения, иначе падение произойдёт на самом
    # индексе — сообщением, в котором не видно ни одного имени.
    assert sql.index("Миграция 167 остановлена") < sql.index("DROP CONSTRAINT")


def test_migration_does_not_delete_or_rename_rows():
    """Данные категорий миграция не трогает: разбор дублей — ручная работа."""
    sql = _sql()
    assert "DELETE FROM mydb.categories" not in sql
    assert "UPDATE mydb.categories" not in sql
