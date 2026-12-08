from pathlib import Path

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "158_app_feedback.sql"


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_wrapped_in_transaction():
    """Шапка файла — комментарий, поэтому BEGIN ищем как строку, а не как начало."""
    sql = _sql().strip()
    assert "BEGIN;" in sql
    assert sql.endswith("COMMIT;")


def test_creates_both_tables():
    sql = _sql()
    for table in ("support.app_feedback", "support.app_feedback_media"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql


def test_account_is_nullable_and_survives_account_deletion():
    """Анонимная жалоба — штатный случай, а баг переживает своего автора."""
    sql = _sql()
    assert "REFERENCES customer.oauth_accounts(id) ON DELETE SET NULL" in sql
    assert "account_id   BIGINT REFERENCES" in sql  # без NOT NULL


def test_media_dies_with_its_feedback():
    assert "REFERENCES support.app_feedback(id) ON DELETE CASCADE" in _sql()


def test_only_two_statuses_allowed():
    sql = _sql()
    assert "CHECK (status IN ('new', 'resolved'))" in sql


def test_queue_index_present():
    assert "idx_app_feedback_status" in _sql()


def test_technical_columns_present():
    sql = _sql()
    for column in ("platform", "os_version", "app_version", "build_number",
                   "device_model", "device_id", "city_id"):
        assert column in sql
