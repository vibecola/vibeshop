"""Миграция 169 читается в CI, где живой базы нет.

Она снимает колонки и пересоздаёт уникальный индекс имени. Промахи здесь
проходят накат молча: забытое условие индекса оставит его частичным по
несуществующей колонке (накат упадёт уже на проде), индекс, пересозданный после
DROP COLUMN, оставит окно без защиты имени, а проверка после удаления ничего не
остановит.
"""
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "169_drop_category_tombstone_columns.sql"
)


def _code() -> str:
    sql = MIGRATION.read_text(encoding="utf-8")
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_all_tombstone_columns_and_their_index_go():
    code = _code()
    for column in ("merged_into_id", "merged_at", "merged_by"):
        assert f"DROP COLUMN IF EXISTS {column}" in code
    assert "DROP INDEX IF EXISTS mydb.idx_categories_merged_into" in code


def test_name_index_is_case_folded_without_predicate():
    code = _code()
    create = code[code.index("CREATE UNIQUE INDEX uq_categories_name_lower"):]
    create = create[: create.index(";")]
    assert "ON mydb.categories (lower(name))" in create
    # Ни надгробий, ни is_verified: ожидающее предложение держит имя честно.
    assert "WHERE" not in create
    assert "is_verified" not in create


def test_guard_runs_before_anything_is_dropped():
    code = _code()
    first_drop = code.index("DROP INDEX IF EXISTS mydb.uq_categories_name_lower")
    assert code.index("Миграция 169 остановлена: у категорий заполнены merged_*") < first_drop
    assert code.index("HAVING count(*) > 1") < first_drop


def test_name_index_is_recreated_before_columns_drop():
    code = _code()
    assert code.index("CREATE UNIQUE INDEX uq_categories_name_lower") < code.index("DROP COLUMN")


def test_migration_does_not_touch_rows():
    code = _code()
    assert "DELETE FROM" not in code
    assert "UPDATE mydb.categories" not in code
