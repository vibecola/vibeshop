import re
from pathlib import Path

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "106_create_support.sql"


def test_migration_file_exists():
    assert MIGRATION.exists()


def test_creates_support_schema_and_tables():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "CREATE SCHEMA IF NOT EXISTS support" in sql
    for table in ("support.tickets", "support.messages",
                  "support.media", "support.message_revisions"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql


def test_wrapped_in_transaction():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sql.strip().startswith("BEGIN;")
    assert sql.strip().endswith("COMMIT;")


def test_ticket_status_and_author_role_constraints():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert re.search(r"status\s+VARCHAR", sql)
    assert "'new'" in sql and "'in_progress'" in sql and "'closed'" in sql
    assert "'user'" in sql and "'admin'" in sql and "'system'" in sql


def test_atomic_claim_index_present():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "idx_support_tickets_status" in sql


READS = Path(__file__).resolve().parent.parent / "migrations" / "160_support_ticket_reads.sql"


def test_ticket_reads_migration_exists_and_is_transactional():
    assert READS.exists()
    sql = READS.read_text(encoding="utf-8")
    assert sql.strip().startswith("BEGIN;")
    assert sql.strip().endswith("COMMIT;")


def test_ticket_reads_key_includes_reader_role():
    # Автор и исполнитель могут быть одним человеком (администратор завёл
    # обращение сам). Без роли в ключе две его позиции столкнулись бы.
    sql = READS.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS support.ticket_reads" in sql
    assert "PRIMARY KEY (ticket_id, reader_id, reader_role)" in sql
    assert "CHECK (reader_role IN ('user', 'admin'))" in sql


def test_ticket_reads_backfills_both_old_pointers():
    sql = READS.read_text(encoding="utf-8")
    assert "user_last_read_id IS NOT NULL" in sql
    assert "assignee_last_read_id IS NOT NULL" in sql
    assert sql.count("INSERT INTO support.ticket_reads") == 2
    # Повторный прогон миграции не должен падать на уже перенесённых строках.
    assert sql.count("ON CONFLICT (ticket_id, reader_id, reader_role) DO NOTHING") == 2


def test_ticket_reads_keeps_old_columns():
    # Миграции forward-only: откат деплоя — возврат образа, и старый код должен
    # найти колонки на месте.
    sql = READS.read_text(encoding="utf-8")
    assert "DROP COLUMN" not in sql


def test_unread_supporting_indexes_added():
    sql = READS.read_text(encoding="utf-8")
    assert "idx_support_tickets_last_message" in sql
    assert "idx_support_messages_unread" in sql
