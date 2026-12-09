from pathlib import Path


def test_manual_sync_request_migration_has_column_and_partial_index() -> None:
    sql = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "020_feed_manual_sync_requests.sql"
    ).read_text(encoding="utf-8")

    assert "sync_requested_at TIMESTAMPTZ" in sql
    assert "WHERE sync_requested_at IS NOT NULL" in sql
