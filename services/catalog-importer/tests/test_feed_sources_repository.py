from datetime import timedelta

import pytest

from catalog_importer.services import feed_sources

pytestmark = pytest.mark.asyncio


async def _cleanup(pg_pool, company_id):
    await pg_pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
    )


async def test_create_and_get(pg_pool, fresh_company_id):
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/feed.yml",
            interval_hours=6,
        )
        assert fs["next_sync_at"] is not None  # = now() при создании
        assert fs["importer_slug"] == "yml"
        assert fs["delete_missing"] is True
        assert fs["enabled"] is True

        got = await feed_sources.get(pg_pool, fs["id"])
        assert got["url"] == "https://x/feed.yml"
        assert got["interval_hours"] == 6
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_create_disabled_for_one_shot_import(pg_pool, fresh_company_id):
    """Разовый импорт: фид создаётся выключенным — планировщик его не подхватит,
    но запись остаётся (синхронизировать можно вручную)."""
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/once.yml",
            interval_hours=24,
            enabled=False,
        )
        assert fs["enabled"] is False

        rows = await feed_sources.due_for_sync(pg_pool)
        assert fs["id"] not in {r["id"] for r in rows}

        queued = await feed_sources.request_sync_now(pg_pool, fs["id"])
        assert queued["last_sync_status"] == "queued"
        assert queued["sync_requested_at"] is not None
        assert queued["last_feed_hash"] is None

        rows = await feed_sources.due_for_sync(pg_pool)
        assert fs["id"] in {r["id"] for r in rows}

        await feed_sources.clear_sync_request(
            pg_pool, fs["id"], queued["sync_requested_at"]
        )
        rows = await feed_sources.due_for_sync(pg_pool)
        assert fs["id"] not in {r["id"] for r in rows}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_list_by_company(pg_pool, fresh_company_id):
    try:
        await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/1.yml", interval_hours=1
        )
        await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/2.yml", interval_hours=2
        )
        items = await feed_sources.list_by_company(pg_pool, fresh_company_id)
        assert len(items) == 2
        assert {i["url"] for i in items} == {"https://x/1.yml", "https://x/2.yml"}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_due_for_sync_returns_only_enabled_and_due(pg_pool, fresh_company_id):
    try:
        due = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/due.yml", interval_hours=1
        )
        disabled = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/off.yml", interval_hours=1
        )
        await feed_sources.update(pg_pool, disabled["id"], enabled=False)
        # ещё один с next_sync_at в будущем — не due
        future = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/fut.yml", interval_hours=1
        )
        await feed_sources.mark_synced(pg_pool, future["id"], status="ok", interval_hours=24)

        rows = await feed_sources.due_for_sync(pg_pool)
        ids = {r["id"] for r in rows}
        assert due["id"] in ids
        assert disabled["id"] not in ids
        assert future["id"] not in ids
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_update_fields(pg_pool, fresh_company_id):
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/a.yml", interval_hours=1
        )
        updated = await feed_sources.update(
            pg_pool,
            fs["id"],
            url="https://x/b.yml",
            interval_hours=12,
            enabled=False,
            delete_missing=False,
        )
        assert updated["url"] == "https://x/b.yml"
        assert updated["interval_hours"] == 12
        assert updated["enabled"] is False
        assert updated["delete_missing"] is False
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_mark_synced_advances_next_sync_at(pg_pool, fresh_company_id):
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/c.yml", interval_hours=3
        )
        result = await feed_sources.mark_synced(
            pg_pool,
            fs["id"],
            status="ok",
            feed_hash="abc123",
            interval_hours=3,
        )
        assert result["last_sync_status"] == "ok"
        assert result["last_feed_hash"] == "abc123"
        assert result["last_sync_at"] is not None
        assert result["next_sync_at"] > result["last_sync_at"]
    finally:
        await _cleanup(pg_pool, fresh_company_id)



async def test_failed_job_forgets_the_feed_hash(pg_pool, fresh_company_id, insert_job):
    """Упавший импорт повторяется на следующем синке, даже если файл тот же.

    Отпечаток пишется при постановке задачи; останься он после её падения,
    планировщик счёл бы неизменённый фид загруженным (`skipped_unchanged`).
    """
    job_id = await insert_job(company_id=fresh_company_id, phase="apply")
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/j.yml", interval_hours=24
        )
        await feed_sources.mark_synced(
            pg_pool, fs["id"], status="running", feed_hash="abc", job_id=job_id,
            interval_hours=24,
        )
        failed = await feed_sources.mark_synced(
            pg_pool, fs["id"], status="failed", error="boom", job_id=job_id,
            interval_hours=24,
        )
        assert failed["last_feed_hash"] is None
        assert failed["enabled"] is True
        # Следующая попытка — по расписанию, через интервал.
        assert failed["next_sync_at"] > failed["last_sync_at"]
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_failed_download_keeps_the_feed_hash(pg_pool, fresh_company_id):
    """Сбой скачивания — задачи нет — прошлую загрузку не отменяет."""
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/k.yml", interval_hours=24
        )
        await feed_sources.mark_synced(
            pg_pool, fs["id"], status="ok", feed_hash="abc", interval_hours=24
        )
        failed = await feed_sources.mark_synced(
            pg_pool, fs["id"], status="failed", error="404", interval_hours=24
        )
        assert failed["last_feed_hash"] == "abc"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_mark_retry_records_the_failure_and_backs_off(pg_pool, fresh_company_id):
    """Временная ошибка видна в источнике, а повтор отодвинут на переданный срок.

    Раньше эта ветка не писала ничего: компания читала «Ещё не обновлялось», а
    планировщик стучался в мёртвую ссылку каждый тик.
    """
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/r.yml", interval_hours=6
        )
        first = await feed_sources.mark_retry(
            pg_pool,
            fs["id"],
            error="хост фида не резолвится: shop.example",
            retry_in=timedelta(minutes=5),
        )
        assert first["last_sync_status"] == "failed"
        assert "shop.example" in first["last_sync_error"]
        assert first["consecutive_failures"] == 1
        assert first["failing_since"] is not None
        assert first["next_sync_at"] > first["last_sync_at"]

        second = await feed_sources.mark_retry(
            pg_pool, fs["id"], error="то же самое", retry_in=timedelta(minutes=15)
        )
        assert second["consecutive_failures"] == 2
        # Начало полосы — начало, а не время последней попытки: по нему решают,
        # сколько она уже длится.
        assert second["failing_since"] == first["failing_since"]
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_successful_sync_forgives_the_whole_streak(pg_pool, fresh_company_id):
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/f.yml", interval_hours=6
        )
        await feed_sources.mark_retry(
            pg_pool, fs["id"], error="503", retry_in=timedelta(minutes=5)
        )
        ok = await feed_sources.mark_synced(
            pg_pool, fs["id"], status="ok", feed_hash="abc", interval_hours=6
        )
        assert ok["consecutive_failures"] == 0
        assert ok["failing_since"] is None
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_delete(pg_pool, fresh_company_id):
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/d.yml", interval_hours=1
        )
        assert await feed_sources.delete(pg_pool, fs["id"]) is True
        assert await feed_sources.get(pg_pool, fs["id"]) is None
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_list_exposes_pending_category_count(pg_pool, fresh_company_id, insert_job):
    """Карточка фида должна показывать, сколько товаров ждут сопоставления:
    без этого синк с нулём загруженных выглядит успешным."""
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    await pg_pool.execute(
        """
        UPDATE catalog_import.jobs
           SET stats = '{"skipped_pending_category": 33}'::jsonb
         WHERE id = $1
        """,
        job_id,
    )
    source = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://pending.test/f.yml", interval_hours=6
    )
    try:
        # до первого синка счётчика нет
        listed = await feed_sources.list_by_company(pg_pool, company_id)
        assert listed[0]["pending_category_count"] == 0

        await feed_sources.mark_synced(
            pg_pool, source["id"], status="ok", job_id=job_id, interval_hours=6
        )

        listed = await feed_sources.list_by_company(pg_pool, company_id)
        assert listed[0]["pending_category_count"] == 33
        assert (await feed_sources.get(pg_pool, source["id"]))["pending_category_count"] == 33
    finally:
        await feed_sources.delete(pg_pool, source["id"])


async def test_title_and_raw_url_are_stored(pg_pool, fresh_company_id):
    """raw_url — ссылка как её ввели: url канонизирован для UNIQUE и запроса,
    а компании показываем то, что она копировала."""
    company_id = fresh_company_id
    raw = "https://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2&c=999"
    canonical = "https://store.tildaapi.com/api/getproductslist/?recid=2&storepartuid=1"
    source = await feed_sources.create(
        pg_pool,
        company_id=company_id,
        url=canonical,
        raw_url=raw,
        title="Бамбуковые панели",
        interval_hours=6,
        importer_slug="tilda",
    )
    try:
        assert source["title"] == "Бамбуковые панели"
        assert source["raw_url"] == raw
        assert source["url"] == canonical

        updated = await feed_sources.update(pg_pool, source["id"], title="Новое имя")
        assert updated["title"] == "Новое имя"
    finally:
        await feed_sources.delete(pg_pool, source["id"])


async def test_raw_url_defaults_to_url(pg_pool, fresh_company_id):
    company_id = fresh_company_id
    url = "https://supplier.test/feed.yml"
    source = await feed_sources.create(
        pg_pool, company_id=company_id, url=url, interval_hours=6
    )
    try:
        assert source["raw_url"] == url
        assert source["title"] is None
    finally:
        await feed_sources.delete(pg_pool, source["id"])


# --- Фиды удалённого аккаунта (миграция 034) ---

async def test_suspended_feeds_are_skipped_and_come_back_as_they_were(pg_pool, fresh_company_id):
    """Аккаунт удалён — фиды стоят; восстановлен — включённый снова в работе,
    а выключенный компанией так и остаётся выключенным."""
    try:
        on = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/on.yml", interval_hours=6,
        )
        off = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/off.yml",
            interval_hours=6, enabled=False,
        )

        assert await feed_sources.suspend_for_company(pg_pool, fresh_company_id) == 2
        due = {r["id"] for r in await feed_sources.due_for_sync(pg_pool)}
        assert on["id"] not in due and off["id"] not in due

        # Галочка «включён» остановкой не тронута — её и вернёт восстановление.
        assert (await feed_sources.get(pg_pool, on["id"]))["enabled"] is True
        assert (await feed_sources.get(pg_pool, off["id"]))["enabled"] is False
        assert (await feed_sources.get(pg_pool, on["id"]))["account_deleted_at"] is not None

        assert await feed_sources.resume_for_company(pg_pool, fresh_company_id) == 2
        due = {r["id"] for r in await feed_sources.due_for_sync(pg_pool)}
        assert on["id"] in due
        assert off["id"] not in due
        assert (await feed_sources.get(pg_pool, on["id"]))["account_deleted_at"] is None
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_manual_sync_request_waits_out_the_suspension(pg_pool, fresh_company_id):
    """«Синхронизировать сейчас» обходит галочку `enabled`, но не остановку:
    иначе кнопка в админке запускала бы импорт удалённой компании."""
    try:
        fs = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/feed.yml", interval_hours=6,
        )
        await feed_sources.request_sync_now(pg_pool, fs["id"])
        await feed_sources.suspend_for_company(pg_pool, fresh_company_id)

        assert fs["id"] not in {r["id"] for r in await feed_sources.due_for_sync(pg_pool)}

        await feed_sources.resume_for_company(pg_pool, fresh_company_id)
        assert fs["id"] in {r["id"] for r in await feed_sources.due_for_sync(pg_pool)}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_suspension_is_per_company_and_repeat_is_a_noop(pg_pool, fresh_company_id):
    other = fresh_company_id + 1
    try:
        mine = await feed_sources.create(
            pg_pool, company_id=fresh_company_id, url="https://x/mine.yml", interval_hours=6,
        )
        theirs = await feed_sources.create(
            pg_pool, company_id=other, url="https://x/theirs.yml", interval_hours=6,
        )

        assert await feed_sources.suspend_for_company(pg_pool, fresh_company_id) == 1
        first = (await feed_sources.get(pg_pool, mine["id"]))["account_deleted_at"]
        # Повтор (его шлёт очистка аккаунта через месяц) время первой остановки не трогает.
        assert await feed_sources.suspend_for_company(pg_pool, fresh_company_id) == 0
        assert (await feed_sources.get(pg_pool, mine["id"]))["account_deleted_at"] == first

        due = {r["id"] for r in await feed_sources.due_for_sync(pg_pool)}
        assert theirs["id"] in due and mine["id"] not in due
    finally:
        await _cleanup(pg_pool, fresh_company_id)
        await _cleanup(pg_pool, other)


async def test_purge_removes_feeds_and_folder_mappings_of_one_company(pg_pool, fresh_company_id):
    """Месяц на восстановление истёк: фиды, их артикулы и сопоставление папок
    уходят, история задач и чужая компания остаются."""
    other = fresh_company_id + 1

    async def count(table: str, company_id: int) -> int:
        return await pg_pool.fetchval(
            f"SELECT count(*) FROM catalog_import.{table} WHERE company_id = $1", company_id
        )

    try:
        for company_id in (fresh_company_id, other):
            fs = await feed_sources.create(
                pg_pool, company_id=company_id, url="https://x/feed.yml", interval_hours=6,
            )
            await pg_pool.execute(
                "INSERT INTO catalog_import.feed_source_skus (feed_source_id, sku) "
                "VALUES ($1, 'SKU-1')",
                fs["id"],
            )
            await pg_pool.execute(
                """
                INSERT INTO catalog_import.category_mappings
                    (company_id, source_path_raw, source_path_norm, last_seen_at)
                VALUES ($1, 'Мебель', 'мебель', now())
                """,
                company_id,
            )
            # Одна связь от фида, одна от ручной загрузки (feed_source_id пуст).
            await pg_pool.execute(
                """
                INSERT INTO catalog_import.category_path_sources
                    (company_id, source_path_norm, feed_source_id)
                VALUES ($1, 'мебель', $2), ($1, 'мебель', NULL)
                """,
                company_id, fs["id"],
            )

        removed = await feed_sources.purge_for_company(pg_pool, fresh_company_id)

        assert removed == {"feeds": 1, "category_mappings": 1, "category_paths": 2}
        for table in ("feed_sources", "category_mappings", "category_path_sources"):
            assert await count(table, fresh_company_id) == 0
            assert await count(table, other) > 0
        # Артикулы ушли каскадом за своим фидом, чужие на месте.
        assert await pg_pool.fetchval("SELECT count(*) FROM catalog_import.feed_source_skus") >= 1
        # Повтор безвреден.
        assert await feed_sources.purge_for_company(pg_pool, fresh_company_id) == {
            "feeds": 0, "category_mappings": 0, "category_paths": 0,
        }
    finally:
        for company_id in (fresh_company_id, other):
            await pg_pool.execute(
                "DELETE FROM catalog_import.category_path_sources WHERE company_id = $1", company_id
            )
            await pg_pool.execute(
                "DELETE FROM catalog_import.category_mappings WHERE company_id = $1", company_id
            )
            await _cleanup(pg_pool, company_id)
