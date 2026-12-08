"""Миграция 171: платформа и токены провайдера переезжают из аккаунта в сессию (NEC-415)."""
import re
from pathlib import Path

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "171_customer_session_provider_tokens.sql"


def _sql() -> str:
    """Текст без комментариев — чтобы проверки не ловили слова из шапки."""
    return re.sub(r"--[^\n]*", "", MIGRATION.read_text(encoding="utf-8"))


def test_sessions_get_provider_token_columns():
    sql = _sql()
    for column in ("access_token", "refresh_token", "id_token", "token_expires_at"):
        assert re.search(rf"ADD COLUMN IF NOT EXISTS {column}\s", sql), column


def test_existing_sessions_keep_reading_tokens_from_account():
    """DEFAULT TRUE помечает все существующие строки, и сессии, заведённые
    старым api-server во время деплоя, тоже — ни одна не отлетает."""
    assert re.search(r"tokens_on_account\s+boolean NOT NULL DEFAULT TRUE", _sql())


def test_tokens_are_not_copied():
    """Копия гонялась бы со старым кодом, обновляющим токены в аккаунте."""
    sql = _sql()
    assert "UPDATE customer.sessions" not in sql
    assert "INSERT INTO customer.sessions" not in sql


def test_account_platform_becomes_optional_and_is_not_dropped_yet():
    sql = _sql()
    assert re.search(r"ALTER COLUMN platform DROP NOT NULL", sql)
    # старый api-server работает, пока идёт миграция, и пишет platform
    assert "DROP COLUMN" not in sql
    assert "oauth_accounts_provider_provider_user_id_platform_key" not in sql


def test_follow_up_drops_account_platform_and_keeps_account_tokens():
    """196 убирает колонку и старый ключ; токены аккаунта ещё нужны сессиям,
    заведённым до 171."""
    sql = re.sub(r"--[^\n]*", "", (MIGRATION.parent / "196_oauth_accounts_drop_platform.sql").read_text("utf-8"))
    assert re.search(r"DROP CONSTRAINT IF EXISTS oauth_accounts_provider_provider_user_id_platform_key", sql)
    assert re.search(r"DROP COLUMN IF EXISTS platform", sql)
    assert sql.count("DROP COLUMN") == 1
    assert "tokens_on_account" not in sql


def test_one_account_per_person_and_duplicates_stop_the_migration():
    sql = _sql()
    index = sql.index("CREATE UNIQUE INDEX IF NOT EXISTS uq_oauth_accounts_provider_user")
    guard = sql.index("RAISE EXCEPTION")
    assert guard < index
    assert "ON customer.oauth_accounts (provider, provider_user_id)" in sql
