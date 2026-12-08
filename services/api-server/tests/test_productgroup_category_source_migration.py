"""Миграция 170 читается в CI, где живой базы нет.

Она ставит пометку `manual` группам, которые импорт сейчас и так не трогает.
Промахи здесь проходят накат молча: забытая ветка отдаст импорту разложенные
руками товары, пометка до создания колонки упадёт, а пометка без проверки на
существование таблицы сопоставлений уронит накат на пустой базе разработчика.
"""
from pathlib import Path

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "170_productgroup_category_source.sql"


def _code() -> str:
    sql = MIGRATION.read_text(encoding="utf-8")
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_column_has_default_and_check():
    code = _code()
    assert "ADD COLUMN IF NOT EXISTS category_source TEXT NOT NULL DEFAULT 'import'" in code
    assert "CHECK (category_source IN ('import', 'manual'))" in code


def test_marks_come_after_the_column():
    code = _code()
    column_at = code.index("ADD COLUMN IF NOT EXISTS category_source")
    assert code.index("SET category_source = 'manual'") > column_at


def test_groups_without_import_key_are_manual():
    assert "WHERE import_group_key IS NULL" in _code()


def test_mapping_branches_are_guarded_and_use_live_targets():
    code = _code()
    guard_at = code.index("to_regclass('catalog_import.category_mappings')")
    assert code.index("FROM catalog_import.category_mappings") > guard_at
    assert "mydb.live_category_id(m.target_category_id)" in code


def test_groups_without_folder_key_are_protected_too():
    """11 351 группа записана до ключа папки — среди них проходка «Освещения».

    Условие `source_category_norm IS NOT NULL` в третьей ветке оставило бы их
    'import', и первое сопоставление папки после возобновления фида Лайттеха
    вернуло бы разложенное обратно.
    """
    assert "source_category_norm IS NOT NULL" not in _code()


def test_migration_does_not_delete_or_move_categories():
    code = _code()
    assert "DELETE FROM" not in code
    assert "SET category_id" not in code
