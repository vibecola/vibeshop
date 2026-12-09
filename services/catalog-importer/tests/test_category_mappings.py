from datetime import UTC, datetime, timedelta

import pytest

from catalog_importer.services import category_mappings, feed_sources

pytestmark = pytest.mark.asyncio


async def _cleanup(pg_pool, *company_ids):
    for company_id in company_ids:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1",
            company_id,
        )


async def _feed_with_hash(pg_pool, company_id, url="https://x/feed.yml"):
    fs = await feed_sources.create(pg_pool, company_id=company_id, url=url, interval_hours=6)
    await feed_sources.mark_synced(
        pg_pool, fs["id"], status="ok", feed_hash="deadbeef", interval_hours=6
    )
    return fs["id"]


async def _hash(pg_pool, feed_id):
    row = await feed_sources.get(pg_pool, feed_id)
    return row["last_feed_hash"]


async def _next_sync_at(pg_pool, feed_id):
    row = await feed_sources.get(pg_pool, feed_id)
    return row["next_sync_at"]


async def test_upsert_pending_idempotent_and_refreshes_last_seen(pg_pool, fresh_company_id):
    try:
        t1 = datetime.now(UTC) - timedelta(hours=1)
        await category_mappings.upsert_pending(
            pg_pool, fresh_company_id, [("мебель > диваны", "Мебель > Диваны")], seen_at=t1
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert len(rows) == 1
        assert rows[0]["source_path_norm"] == "мебель > диваны"
        assert rows[0]["target_category_id"] is None
        first_seen = rows[0]["last_seen_at"]

        # Повторный засев с более свежим временем и другим raw — та же строка.
        t2 = datetime.now(UTC)
        await category_mappings.upsert_pending(
            pg_pool, fresh_company_id, [("мебель > диваны", "Мебель > Диваны (2)")], seen_at=t2
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert len(rows) == 1
        assert rows[0]["last_seen_at"] > first_seen
        assert rows[0]["source_path_raw"] == "Мебель > Диваны (2)"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_upsert_pending_writes_and_refreshes_product_count(pg_pool, fresh_company_id):
    """product_count пишется из counts и переписывается счётом последнего импорта."""
    try:
        # Первый импорт: 5 товаров под путём.
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("мебель > диваны", "Мебель > Диваны")],
            seen_at=datetime.now(UTC),
            counts={"мебель > диваны": 5},
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert rows[0]["product_count"] == 5

        # Второй импорт того же пути: счёт стал 12 — строка обновляется, не дублируется.
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("мебель > диваны", "Мебель > Диваны")],
            seen_at=datetime.now(UTC),
            counts={"мебель > диваны": 12},
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert len(rows) == 1
        assert rows[0]["product_count"] == 12
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_upsert_pending_no_longer_stores_sample_names(pg_pool, fresh_company_id):
    """sample_names больше не заполняются: товары папки видны в каталоге сами."""
    try:
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("мебель > диваны", "Мебель > Диваны"), ("a", "A")],
            seen_at=datetime.now(UTC),
            samples={"мебель > диваны": ["Диван Осло", "Диван Рим"]},  # игнорируется
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        by_norm = {r["source_path_norm"]: r["sample_names"] for r in rows}
        assert by_norm == {"мебель > диваны": [], "a": []}

        # Следующий импорт принёс другие товары — sample_names по-прежнему пуст.
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("мебель > диваны", "Мебель > Диваны")],
            seen_at=datetime.now(UTC),
            samples={"мебель > диваны": ["Диван Токио"]},
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        by_norm = {r["source_path_norm"]: r["sample_names"] for r in rows}
        assert by_norm["мебель > диваны"] == []
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_upsert_pending_defaults_product_count_to_zero(pg_pool, fresh_company_id):
    """Без counts (или если норма не в словаре) product_count = 0."""
    try:
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("a", "A"), ("b", "B")],
            seen_at=datetime.now(UTC),
            counts={"a": 3},  # для "b" счёта нет
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        by_norm = {r["source_path_norm"]: r["product_count"] for r in rows}
        assert by_norm == {"a": 3, "b": 0}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_set_target_preserves_seeded_product_count(pg_pool, fresh_company_id):
    """Ручной маппинг сохраняет product_count, засеянный импортом."""
    try:
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("мебель > диваны", "Мебель > Диваны")],
            seen_at=datetime.now(UTC),
            counts={"мебель > диваны": 8},
        )
        row = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Мебель > Диваны",
            source_path_norm="мебель > диваны",
            target_category_id=42,
        )
        # RETURNING отдаёт product_count, и он не обнулился при маппинге.
        assert row["product_count"] == 8
        mapped = await category_mappings.list_mappings(
            pg_pool, fresh_company_id, unmapped=False, limit=10, offset=0
        )
        assert mapped[0]["product_count"] == 8
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_upsert_pending_does_not_clear_target(pg_pool, fresh_company_id):
    try:
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Мебель > Диваны",
            source_path_norm="мебель > диваны",
            target_category_id=42,
        )
        # Повторный засев на импорте не должен размапить.
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("мебель > диваны", "Мебель > Диваны")],
            seen_at=datetime.now(UTC),
        )
        targets = await category_mappings.lookup_targets(
            pg_pool, fresh_company_id, ["мебель > диваны"]
        )
        assert targets == {"мебель > диваны": 42}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_upsert_pending_empty_is_noop(pg_pool, fresh_company_id):
    try:
        await category_mappings.upsert_pending(
            pg_pool, fresh_company_id, [], seen_at=datetime.now(UTC)
        )
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert rows == []
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_upsert_pending_does_not_reset_feed_hash(pg_pool, fresh_company_id):
    """Засев на импорте — не пользовательская правка, хэши фидов не трогаем."""
    try:
        feed_id = await _feed_with_hash(pg_pool, fresh_company_id)
        assert await _hash(pg_pool, feed_id) == "deadbeef"
        await category_mappings.upsert_pending(
            pg_pool, fresh_company_id, [("a", "A")], seen_at=datetime.now(UTC)
        )
        # Повторный засев существующего пути — тоже без сброса.
        await category_mappings.upsert_pending(
            pg_pool, fresh_company_id, [("a", "A")], seen_at=datetime.now(UTC)
        )
        assert await _hash(pg_pool, feed_id) == "deadbeef"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_lookup_targets_returns_only_mapped(pg_pool, fresh_company_id):
    try:
        now = datetime.now(UTC)
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("a", "A"), ("b", "B")],
            seen_at=now,
        )
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=7,
        )
        result = await category_mappings.lookup_targets(
            pg_pool, fresh_company_id, ["a", "b", "missing"]
        )
        assert result == {"a": 7}
        assert await category_mappings.lookup_targets(pg_pool, fresh_company_id, []) == {}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_mapping_change_no_longer_resyncs_feeds(pg_pool, fresh_company_id):
    """Категорию товарам ставит api-server в момент сопоставления — перегонять
    фид ради одной папки больше не нужно, и хэш источника не трогаем."""
    try:
        feed_id = await _feed_with_hash(pg_pool, fresh_company_id)
        row = await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="Мебель", source_path_norm="мебель", target_category_id=5,
        )
        await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="Мебель", source_path_norm="мебель", target_category_id=None,
        )
        deleted = await category_mappings.delete_mapping(pg_pool, fresh_company_id, row["id"])

        assert deleted["source_path_norm"] == "мебель"
        assert await _hash(pg_pool, feed_id) == "deadbeef"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_set_target_repeat_updates_same_row_and_unmaps(pg_pool, fresh_company_id):
    """Повторный set_target по тому же norm обновляет ТУ ЖЕ строку (не дублирует),
    а target_category_id=None снимает связь — строка возвращается в unmapped.
    Хэш фида не трогается (см. test_mapping_change_no_longer_resyncs_feeds)."""
    try:
        feed_id = await _feed_with_hash(pg_pool, fresh_company_id)

        row = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Мебель > Диваны",
            source_path_norm="мебель > диваны",
            target_category_id=99,
        )
        assert row["target_category_id"] == 99

        # Тот же norm, другой raw и target — та же строка, не дубль.
        updated = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Мебель > Диваны (new)",
            source_path_norm="мебель > диваны",
            target_category_id=100,
        )
        assert updated["id"] == row["id"]
        assert updated["target_category_id"] == 100
        assert updated["source_path_raw"] == "Мебель > Диваны (new)"

        # target_category_id=None снимает связь — строка снова pending.
        unmapped_row = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Мебель > Диваны (new)",
            source_path_norm="мебель > диваны",
            target_category_id=None,
        )
        assert unmapped_row["id"] == row["id"]
        assert unmapped_row["target_category_id"] is None
        pending = await category_mappings.list_mappings(
            pg_pool, fresh_company_id, unmapped=True, limit=10, offset=0
        )
        assert [r["source_path_norm"] for r in pending] == ["мебель > диваны"]

        # Хэш фида не сбрасывается ни на одном из шагов.
        assert await _hash(pg_pool, feed_id) == "deadbeef"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_set_targets_batch_returns_rows_in_one_transaction(pg_pool, fresh_company_id):
    try:
        rows = await category_mappings.set_targets_batch(
            pg_pool, fresh_company_id,
            [("Паркет", "паркет"), ("Доска > Дуб", "доска > дуб")],
            target_category_id=None,
        )
        assert sorted(r["source_path_norm"] for r in rows) == ["доска > дуб", "паркет"]
        assert all(r["target_category_id"] is None for r in rows)
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_set_targets_batch_dedups_by_norm_first_raw_wins(pg_pool, fresh_company_id):
    """Две source_path, нормализующиеся в один ключ (регистр/пробелы), — одна
    папка: батч должен вернуть ровно одну строку на неё, не две с одинаковым id."""
    try:
        rows = await category_mappings.set_targets_batch(
            pg_pool, fresh_company_id,
            [("Паркет", "паркет"), (" паркет ", "паркет"), ("Доска", "доска")],
            target_category_id=None,
        )
        assert len(rows) == 2
        ids = {r["id"] for r in rows}
        assert len(ids) == 2  # оба id различны, дубля по одной папке нет
        by_norm = {r["source_path_norm"]: r for r in rows}
        assert by_norm["паркет"]["source_path_raw"] == "Паркет"  # первый raw победил
        assert by_norm["доска"]["source_path_raw"] == "Доска"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_delete_mapping_company_scoped_and_resets_hash(pg_pool, fresh_company_id):
    other_company = fresh_company_id + 1
    try:
        row = await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=1,
        )

        # Чужая компания по этому id ничего не удаляет.
        assert await category_mappings.delete_mapping(pg_pool, other_company, row["id"]) is None
        still = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert len(still) == 1

        # Своя компания — удаляет и возвращает строку.
        deleted = await category_mappings.delete_mapping(pg_pool, fresh_company_id, row["id"])
        assert deleted["id"] == row["id"]
        gone = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        assert gone == []
    finally:
        await _cleanup(pg_pool, fresh_company_id, other_company)


async def test_retarget_moves_target_and_resets_hash(pg_pool, fresh_company_id):
    try:
        feed_id = await _feed_with_hash(pg_pool, fresh_company_id)
        # Строка с target=5.
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=5,
        )
        # Сбрасываем хэш обратно после set_target, чтобы проверить именно retarget.
        await feed_sources.mark_synced(
            pg_pool, feed_id, status="ok", feed_hash="deadbeef", interval_hours=6
        )
        assert await _hash(pg_pool, feed_id) == "deadbeef"
        # Далёкий next_sync_at — retarget должен его подтянуть.
        now = datetime.now(UTC)
        await feed_sources.set_next_sync_at(pg_pool, feed_id, now + timedelta(hours=24))

        affected = await category_mappings.retarget(pg_pool, 5, 8)
        # Список id, а не число: по нему откат слияния возвращает ровно эти папки.
        assert len(affected) == 1

        assert await category_mappings.lookup_targets(pg_pool, fresh_company_id, ["a"]) == {"a": 8}
        assert await _hash(pg_pool, feed_id) is None
        # retarget тоже подтягивает next_sync_at целевой компании в окно ~5 минут.
        nsa = await _next_sync_at(pg_pool, feed_id)
        assert now + timedelta(minutes=4) < nsa < now + timedelta(minutes=6)
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_retarget_by_ids_moves_only_the_listed_rows(pg_pool, fresh_company_id):
    """Откат слияния двигает ровно те папки, которые слияние перенацелило.

    Зеркальный вызов «перевести всё с цели на источник» утащил бы за собой и
    папки, которые на цель указывали всегда: разделить их по одному
    `target_category_id` нечем.
    """
    try:
        await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="A", source_path_norm="a", target_category_id=5,
        )
        await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="B", source_path_norm="b", target_category_id=5,
        )
        moved = await category_mappings.retarget(pg_pool, 5, 8)
        assert len(moved) == 2

        # Возвращаем только первую.
        rows = await category_mappings.list_mappings(pg_pool, fresh_company_id, limit=10, offset=0)
        first = next(r["id"] for r in rows if r["source_path_norm"] == "a")
        back = await category_mappings.retarget(pg_pool, 8, 5, [first])

        assert back == [first]
        targets = await category_mappings.lookup_targets(pg_pool, fresh_company_id, ["a", "b"])
        assert targets == {"a": 5, "b": 8}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_retarget_by_ids_skips_rows_moved_on_by_hand(pg_pool, fresh_company_id):
    """Папку, перенацеленную человеком после слияния, откат не трогает.

    Условие по `target_category_id` остаётся и при явном списке: это то же
    правило, по которому откат возвращает товарные группы.
    """
    try:
        await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="A", source_path_norm="a", target_category_id=5,
        )
        moved = await category_mappings.retarget(pg_pool, 5, 8)
        # Человек увёл папку в третью категорию, пока слияние жило.
        await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="A", source_path_norm="a", target_category_id=42,
        )

        assert await category_mappings.retarget(pg_pool, 8, 5, moved) == []
        assert await category_mappings.lookup_targets(pg_pool, fresh_company_id, ["a"]) == {"a": 42}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_retarget_with_empty_id_list_does_nothing(pg_pool, fresh_company_id):
    """Пустой список — не то же, что «списка нет»: двигать нечего."""
    try:
        await category_mappings.set_target(
            pg_pool, fresh_company_id,
            source_path_raw="A", source_path_norm="a", target_category_id=5,
        )
        assert await category_mappings.retarget(pg_pool, 5, 8, []) == []
        assert await category_mappings.lookup_targets(pg_pool, fresh_company_id, ["a"]) == {"a": 5}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_retarget_hash_scoped_to_target_company(pg_pool, fresh_company_id):
    """Мульти-компания: хэш сбрасывается только у компании, чей target переехал.
    Компания с target на другую категорию (не from_category_id) не тронута."""
    company_a = fresh_company_id
    company_b = fresh_company_id + 1000
    try:
        # Компания A: маппинг с target=501 (переедет на 502).
        await category_mappings.set_target(
            pg_pool,
            company_a,
            source_path_raw="A",
            source_path_norm="a",
            target_category_id=501,
        )
        feed_a = await _feed_with_hash(pg_pool, company_a)
        # Компания B: маппинг с target на другую категорию (999) — retarget его не трогает.
        await category_mappings.set_target(
            pg_pool,
            company_b,
            source_path_raw="B",
            source_path_norm="b",
            target_category_id=999,
        )
        feed_b = await _feed_with_hash(pg_pool, company_b)
        assert await _hash(pg_pool, feed_a) == "deadbeef"
        assert await _hash(pg_pool, feed_b) == "deadbeef"

        affected = await category_mappings.retarget(pg_pool, 501, 502)
        assert len(affected) == 1

        assert await category_mappings.lookup_targets(pg_pool, company_a, ["a"]) == {"a": 502}
        # Компания B не тронута: target остался 999.
        assert await category_mappings.lookup_targets(pg_pool, company_b, ["b"]) == {"b": 999}
        # Хэш сброшен только у target-компании A; B не тронут.
        assert await _hash(pg_pool, feed_a) is None
        assert await _hash(pg_pool, feed_b) == "deadbeef"
    finally:
        await _cleanup(pg_pool, company_a, company_b)


async def test_list_mappings_unmapped_and_ordering(pg_pool, fresh_company_id):
    try:
        base = datetime.now(UTC) - timedelta(hours=5)
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("old", "Old")],
            seen_at=base,
        )
        await category_mappings.upsert_pending(
            pg_pool,
            fresh_company_id,
            [("new", "New")],
            seen_at=base + timedelta(hours=1),
        )
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw="Old",
            source_path_norm="old",
            target_category_id=3,
        )

        all_rows = await category_mappings.list_mappings(
            pg_pool, fresh_company_id, limit=10, offset=0
        )
        assert [r["source_path_norm"] for r in all_rows] == ["new", "old"]

        unmapped = await category_mappings.list_mappings(
            pg_pool, fresh_company_id, unmapped=True, limit=10, offset=0
        )
        assert [r["source_path_norm"] for r in unmapped] == ["new"]

        mapped = await category_mappings.list_mappings(
            pg_pool, fresh_company_id, unmapped=False, limit=10, offset=0
        )
        assert [r["source_path_norm"] for r in mapped] == ["old"]
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_delete_stale_unmapped_removes_only_old_unmapped(pg_pool, fresh_company_id):
    """Пути от удалённого фида иначе висят в списке вечно и компания не отличает
    мёртвые строки от живых."""
    company_id = fresh_company_id
    old = datetime.now(UTC) - timedelta(days=60)
    fresh = datetime.now(UTC)

    await category_mappings.upsert_pending(
        pg_pool, company_id, [("мёртвый путь", "Мёртвый путь")], seen_at=old, counts={}
    )
    await category_mappings.upsert_pending(
        pg_pool, company_id, [("живой путь", "Живой путь")], seen_at=fresh, counts={}
    )
    # сопоставленный и давно не встречавшийся — удалять НЕЛЬЗЯ: он задаёт, куда
    # лить товары, и его пропажа увела бы их в pending на следующем синке
    await category_mappings.set_target(
        pg_pool,
        company_id,
        source_path_raw="Старый но сопоставленный",
        source_path_norm="старый но сопоставленный",
        target_category_id=7,
    )
    await pg_pool.execute(
        """
        UPDATE catalog_import.category_mappings SET last_seen_at = $2
         WHERE company_id = $1 AND target_category_id IS NOT NULL
        """,
        company_id,
        old,
    )

    try:
        removed = await category_mappings.delete_stale_unmapped(pg_pool, older_than_days=30)
        assert removed >= 1

        left = await pg_pool.fetch(
            "SELECT source_path_raw FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )
        paths = {row["source_path_raw"] for row in left}
        assert "Мёртвый путь" not in paths
        assert "Живой путь" in paths
        assert "Старый но сопоставленный" in paths
    finally:
        await _cleanup(pg_pool, company_id)


async def test_touch_company_pending_keeps_paths_alive(pg_pool, fresh_company_id):
    """skipped_unchanged не создаёт задачу → upsert_pending не выполняется.
    Без явной отметки last_seen_at замирает и вычистка снесёт живой список."""
    company_id = fresh_company_id
    stale = datetime.now(UTC) - timedelta(days=60)
    await category_mappings.upsert_pending(
        pg_pool, company_id, [("путь", "Путь")], seen_at=stale, counts={}
    )
    await category_mappings.set_target(
        pg_pool,
        company_id,
        source_path_raw="Сопоставленный",
        source_path_norm="сопоставленный",
        target_category_id=5,
    )
    await pg_pool.execute(
        """
        UPDATE catalog_import.category_mappings SET last_seen_at = $2
         WHERE company_id = $1 AND target_category_id IS NOT NULL
        """,
        company_id,
        stale,
    )

    try:
        now = datetime.now(UTC)
        touched = await category_mappings.touch_company_pending(pg_pool, company_id, seen_at=now)
        assert touched == 1  # сопоставленный не трогаем — ему порог не грозит

        removed = await category_mappings.delete_stale_unmapped(pg_pool, older_than_days=30)
        assert removed == 0

        left = {
            row["source_path_raw"]
            for row in await pg_pool.fetch(
                "SELECT source_path_raw FROM catalog_import.category_mappings WHERE company_id=$1",
                company_id,
            )
        }
        assert left == {"Путь", "Сопоставленный"}
    finally:
        await _cleanup(pg_pool, company_id)
