"""Одноразовый сброс отпечатков фидов (переход на импорт без категории)."""

from pathlib import Path

import pytest

from catalog_importer.services import feed_sources

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "028_reset_feed_hashes_for_folder_assignment.sql"

_URL = "https://example.com/feed-028.yml"


class _Rollback(Exception):
    pass


def test_migration_028_is_a_plain_sql_migration() -> None:
    # Одноразовость держится на `schema_migrations`: будь это бэкфилл, он бы
    # сбрасывал хэши всех фидов на каждой выкладке.
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "UPDATE catalog_import.feed_sources" in sql
    assert "last_feed_hash = NULL" in sql
    backfills = (ROOT / "catalog_importer" / "backfills.py").read_text(encoding="utf-8")
    assert "last_feed_hash = NULL" not in backfills.split("async def run_backfills", 1)[1]


@pytest.mark.asyncio
async def test_migration_028_resets_hash_so_next_sync_reparses(pg_pool, fresh_company_id):
    fs = await feed_sources.create(
        pg_pool,
        company_id=fresh_company_id,
        url=_URL,
        interval_hours=6,
        importer_slug="yml",
    )
    try:
        await feed_sources.mark_synced(
            pg_pool, fs["id"], status="ok", feed_hash="deadbeef", interval_hours=6
        )
        sql = MIGRATION.read_text(encoding="utf-8")
        # В транзакции с откатом: миграция касается ВСЕХ фидов, а общая
        # локальная БД — не место сбрасывать чужие хэши ради теста.
        async with pg_pool.acquire() as conn:
            with pytest.raises(_Rollback):
                async with conn.transaction():
                    await conn.execute(sql)
                    got = await conn.fetchval(
                        "SELECT last_feed_hash FROM catalog_import.feed_sources WHERE id = $1",
                        fs["id"],
                    )
                    assert got is None
                    raise _Rollback()
        # откат вернул хэш — тест ничего за собой не оставил
        assert (await feed_sources.get(pg_pool, fs["id"]))["last_feed_hash"] == "deadbeef"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", fresh_company_id
        )
