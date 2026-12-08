"""Миграция 168 читается в CI, где живой базы нет.

Она удаляет строки категорий. Промахи здесь проходят накат молча: снимок,
взятый после удаления, пуст; проверка, поставленная после DELETE, ничего не
остановит; удалённые колонки merged_* уронят старый код, который несколько
секунд ещё работает во время выката.
"""
from pathlib import Path

MIGRATION = (
    Path(__file__).resolve().parent.parent
    / "migrations"
    / "168_category_merges_without_tombstones.sql"
)


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def _code() -> str:
    return "\n".join(line for line in _sql().splitlines() if not line.lstrip().startswith("--"))


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_live_category_function_follows_active_merges():
    code = _code()
    assert "CREATE OR REPLACE FUNCTION mydb.live_category_id" in code
    assert "m.status = 'active'" in code
    # Цикл в записях не должен вешать запрос.
    assert "depth < 20" in code


def test_snapshots_and_guard_come_before_delete():
    code = _code()
    delete_at = code.index("DELETE FROM mydb.categories WHERE merged_into_id IS NOT NULL")
    assert code.index("SET source_snapshot") < delete_at
    assert code.index("Миграция 168 остановлена") < delete_at
    # Снимок без колонок надгробия — откат не должен их воскресить.
    assert "- 'merged_into_id'" in code


def test_history_keys_no_longer_reference_categories():
    code = _code()
    assert "DROP CONSTRAINT IF EXISTS category_merges_source_id_fkey" in code
    assert "DROP CONSTRAINT IF EXISTS category_merges_target_id_fkey" in code
    assert "ADD CONSTRAINT" not in code


def test_tombstone_columns_survive_this_deploy():
    """Старый код во время выката читает merged_into_id — колонки удаляет следующая миграция."""
    assert "DROP COLUMN" not in _code()
