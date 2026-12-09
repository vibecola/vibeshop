from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "009_image_cancel_status.sql"


def test_migration_009_file_exists() -> None:
    assert MIGRATION.is_file()


def test_migration_009_adds_images_cancelled_job_status() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "'images_cancelled'" in sql
    assert "catalog_import_jobs_status_check" in sql


def test_migration_009_adds_cancelled_image_task_status() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "'cancelled'" in sql
    assert "catalog_import_image_tasks_status_check" in sql
