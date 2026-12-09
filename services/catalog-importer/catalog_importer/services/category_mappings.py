from __future__ import annotations

from datetime import datetime
from uuid import UUID

import asyncpg

_MAPPING_COLS = (
    "id, company_id, source_path_norm, source_path_raw, "
    "target_category_id, product_count, sample_names, last_seen_at, created_at, updated_at"
)

_LIST_COLS = (
    "id, source_path_raw, source_path_norm, target_category_id, "
    "product_count, sample_names, last_seen_at"
)

# Сброс хэша фида + подтягивание next_sync_at при правке маппинга. `{where}`
# подставляет условие по компании (одной или списку). CASE — потому что Postgres
# LEAST игнорирует NULL; подробности см. в `_reset_company_feed_hashes`.
_RESET_SQL = """
    UPDATE catalog_import.feed_sources
       SET last_feed_hash = NULL,
           next_sync_at = CASE
               WHEN next_sync_at IS NULL THEN NULL
               ELSE LEAST(next_sync_at, now() + interval '5 minutes')
           END,
           updated_at = now()
     WHERE {where}
"""


async def _reset_company_feed_hashes(conn: asyncpg.Connection, company_id: int) -> None:
    """Сбросить last_feed_hash у всех фидов компании и подтянуть next_sync_at.

    Нужен, чтобы после изменения маппинга ближайший автосинк не был пропущен
    по неизменённому хэшу и товары пере-разложились в новую категорию.

    Дополнительно подтягиваем next_sync_at к «сейчас + 5 минут», иначе при
    большом interval_hours пользователь увидит результат правки только через
    сутки. 5 минут — дебаунс на пачку правок; LEAST не отодвигает срок дальше,
    если следующий тик уже раньше.

    Важно про NULL: в Postgres LEAST ИГНОРИРУЕТ NULL (LEAST(NULL, x) = x, а не
    NULL). Поэтому NULL обрабатываем явным CASE и оставляем NULL: в due_for_sync
    NULL означает «пора сейчас», и подтягивание такого фида к +5 минут наоборот
    ОТОДВИНУЛО бы уже-due синк. Так due-фид (NULL или срок в прошлом) остаётся due.
    """
    await conn.execute(
        _RESET_SQL.format(where="company_id = $1"),
        company_id,
    )


async def _reset_feed_hashes_for_companies(
    conn: asyncpg.Connection, company_ids: list[int]
) -> None:
    """Сбросить last_feed_hash и подтянуть next_sync_at у фидов компаний одним запросом.

    Семантика next_sync_at/LEAST/NULL/CASE — см. `_reset_company_feed_hashes`.
    """
    if not company_ids:
        return
    await conn.execute(
        _RESET_SQL.format(where="company_id = ANY($1::bigint[])"),
        company_ids,
    )


async def upsert_pending(
    pool: asyncpg.Pool,
    company_id: int,
    entries: list[tuple[str, str]],
    *,
    seen_at: datetime,
    counts: dict[str, int] | None = None,
    samples: dict[str, list[str]] | None = None,
) -> None:
    """Идемпотентно засеять пути категорий поставщика как «ожидающие маппинга».

    `entries` — список `(source_path_norm, source_path_raw)`. `counts` — сколько
    товаров текущего импорта пришлось на каждый `source_path_norm` (по умолчанию 0,
    если норма не в словаре). Новые строки вставляются с `target_category_id = NULL`
    и `last_seen_at = seen_at`. Для существующих строк обновляются `last_seen_at`,
    `source_path_raw`, `product_count`, `updated_at` — маппинг
    (`target_category_id`) не трогается, хэши фидов не сбрасываются (это засев на
    импорте, а не правка пользователя). `product_count` всегда переписывается
    последним импортом: это снимок того, что в фиде сейчас, а не накопленная
    история.

    `sample_names` больше не заполняются — товары папки лежат в каталоге сами
    (кабинет показывает их фильтром по папке). Параметр `samples` оставлен ради
    совместимости вызовов.
    """
    if not entries:
        return
    counts = counts or {}
    await pool.executemany(
        """
        INSERT INTO catalog_import.category_mappings
            (company_id, source_path_norm, source_path_raw, product_count,
             sample_names, last_seen_at)
        VALUES ($1, $2, $3, $4, $5, $6)
        ON CONFLICT (company_id, source_path_norm) DO UPDATE
           SET last_seen_at = EXCLUDED.last_seen_at,
               source_path_raw = EXCLUDED.source_path_raw,
               product_count = EXCLUDED.product_count,
               sample_names = EXCLUDED.sample_names,
               updated_at = now()
        """,
        [
            (
                company_id,
                norm,
                raw,
                int(counts.get(norm, 0)),
                [],
                seen_at,
            )
            for norm, raw in entries
        ],
    )


async def record_path_sources(
    pool: asyncpg.Pool,
    company_id: int,
    norms: list[str],
    *,
    feed_source_id: UUID | None,
) -> None:
    """Запомнить, что эти пути были в выгрузке этого источника.

    `feed_source_id=None` — загрузка файлом. Пишутся ВСЕ пути прогона, а не
    только ожидающие: папку, которую потом вернут в очередь, должен защищать и
    тот источник, что приносил её, пока она была сопоставлена.

    Источник, удалённый посреди прогона, пропускается молча: защищать его пути
    уже нечем, а падение задачи из-за внешнего ключа ничего бы не спасло.
    """
    unique = list(dict.fromkeys(norm for norm in norms if norm))
    if not unique:
        return
    try:
        await pool.execute(
            """
            INSERT INTO catalog_import.category_path_sources
                (company_id, source_path_norm, feed_source_id)
            SELECT $1, norm, $3::uuid
              FROM unnest($2::text[]) AS norm
             WHERE $3::uuid IS NULL
                OR EXISTS (
                    SELECT 1 FROM catalog_import.feed_sources WHERE id = $3::uuid
                )
            ON CONFLICT ON CONSTRAINT category_path_sources_key DO NOTHING
            """,
            company_id,
            unique,
            feed_source_id,
        )
    except asyncpg.ForeignKeyViolationError:
        return


async def delete_unmapped_seen_only_by(
    conn: asyncpg.Connection,
    company_id: int,
    feed_source_id: UUID,
) -> int:
    """Удалить несопоставленные пути, которые приносил ТОЛЬКО этот источник.

    Зовётся при удалении источника, в его транзакции и до самого удаления:
    после него связи уйдут каскадом, и отличить «только его» будет не по чему.

    Путь остаётся, если его видел ещё хоть кто-то — другая лента или загрузка
    файлом. Остаются и пути без единой связи: так выглядят папки, засеянные до
    появления связей, и про них неизвестно, чьи они. Их по-прежнему убирает
    30-дневный порог. Сопоставленные не трогаются никогда (см.
    `delete_stale_unmapped`), хэши фидов не сбрасываются — по той же причине.
    """
    status = await conn.execute(
        """
        DELETE FROM catalog_import.category_mappings m
         WHERE m.company_id = $1
           AND m.target_category_id IS NULL
           AND EXISTS (
                SELECT 1 FROM catalog_import.category_path_sources s
                 WHERE s.company_id = m.company_id
                   AND s.source_path_norm = m.source_path_norm
                   AND s.feed_source_id = $2
           )
           AND NOT EXISTS (
                SELECT 1 FROM catalog_import.category_path_sources s
                 WHERE s.company_id = m.company_id
                   AND s.source_path_norm = m.source_path_norm
                   AND s.feed_source_id IS DISTINCT FROM $2
           )
        """,
        company_id,
        feed_source_id,
    )
    return int(status.rsplit(" ", 1)[-1] or 0)


async def lookup_targets(
    pool: asyncpg.Pool,
    company_id: int,
    norms: list[str],
) -> dict[str, int]:
    """Вернуть `{source_path_norm: target_category_id}` только для сопоставленных путей."""
    if not norms:
        return {}
    rows = await pool.fetch(
        """
        SELECT source_path_norm, target_category_id
          FROM catalog_import.category_mappings
         WHERE company_id = $1
           AND source_path_norm = ANY($2::text[])
           AND target_category_id IS NOT NULL
        """,
        company_id,
        norms,
    )
    return {row["source_path_norm"]: row["target_category_id"] for row in rows}


async def lookup_raw_paths(
    pool: asyncpg.Pool,
    company_id: int,
    norms: list[str],
) -> dict[str, str]:
    """`{source_path_norm: source_path_raw}` — как папку написал поставщик.

    Для выгрузки каталога: у товара хранится только ключ папки, а в файл нужно
    её название, которое компания узнает.
    """
    if not norms:
        return {}
    rows = await pool.fetch(
        """
        SELECT source_path_norm, source_path_raw
          FROM catalog_import.category_mappings
         WHERE company_id = $1
           AND source_path_norm = ANY($2::text[])
        """,
        company_id,
        norms,
    )
    return {row["source_path_norm"]: row["source_path_raw"] for row in rows}


async def list_mappings(
    pool: asyncpg.Pool,
    company_id: int,
    *,
    unmapped: bool | None = None,
    limit: int,
    offset: int,
) -> list[dict]:
    """Список маппингов компании, свежие сверху (`last_seen_at DESC`).

    `unmapped=True` — только ожидающие (`target_category_id IS NULL`);
    `unmapped=False` — только сопоставленные; `None` — все.
    """
    conditions = ["company_id = $1"]
    if unmapped is True:
        conditions.append("target_category_id IS NULL")
    elif unmapped is False:
        conditions.append("target_category_id IS NOT NULL")
    where = " AND ".join(conditions)

    rows = await pool.fetch(
        f"""
        SELECT {_LIST_COLS}
          FROM catalog_import.category_mappings
         WHERE {where}
         ORDER BY last_seen_at DESC, id DESC
         LIMIT $2 OFFSET $3
        """,
        company_id,
        limit,
        offset,
    )
    return [dict(row) for row in rows]


async def set_target(
    pool: asyncpg.Pool,
    company_id: int,
    *,
    source_path_raw: str,
    source_path_norm: str,
    target_category_id: int | None,
) -> dict:
    """Создать/обновить связь пути с нашей категорией; вернуть строку.

    На insert `last_seen_at = now()`; на conflict `last_seen_at` не трогается,
    обновляются `target_category_id`, `source_path_raw`, `updated_at`.

    Хэши лент не сбрасываются: категорию товарам ставит api-server в момент
    сопоставления, поэтому перегонять фид ради одной папки больше не нужно.
    """
    row = await pool.fetchrow(
        f"""
        INSERT INTO catalog_import.category_mappings
            (company_id, source_path_norm, source_path_raw,
             target_category_id, last_seen_at)
        VALUES ($1, $2, $3, $4, now())
        ON CONFLICT (company_id, source_path_norm) DO UPDATE
           SET target_category_id = EXCLUDED.target_category_id,
               source_path_raw = EXCLUDED.source_path_raw,
               updated_at = now()
        RETURNING {_MAPPING_COLS}
        """,
        company_id,
        source_path_norm,
        source_path_raw,
        target_category_id,
    )
    return dict(row)


async def set_targets_batch(
    pool: asyncpg.Pool,
    company_id: int,
    entries: list[tuple[str, str]],
    *,
    target_category_id: int | None,
) -> list[dict]:
    """Одна цель для нескольких папок, одной транзакцией. entries — (raw, norm).

    Дедуп по `norm`, первый `raw` побеждает: два source_path с одним и тем же
    норм-ключом (регистр/пробелы) — одна и та же папка, и без дедупа по norm
    два upsert по одному conflict-ключу вернули бы в ответе два элемента с
    одинаковым id.
    """
    by_norm: dict[str, str] = {}
    for raw, norm in entries:
        by_norm.setdefault(norm, raw)

    rows: list[dict] = []
    async with pool.acquire() as conn, conn.transaction():
        for norm, raw in by_norm.items():
            row = await conn.fetchrow(
                f"""
                INSERT INTO catalog_import.category_mappings
                    (company_id, source_path_norm, source_path_raw,
                     target_category_id, last_seen_at)
                VALUES ($1, $2, $3, $4, now())
                ON CONFLICT (company_id, source_path_norm) DO UPDATE
                   SET target_category_id = EXCLUDED.target_category_id,
                       updated_at = now()
                RETURNING {_MAPPING_COLS}
                """,
                company_id, norm, raw, target_category_id,
            )
            rows.append(dict(row))
    return rows


async def delete_mapping(
    pool: asyncpg.Pool,
    company_id: int,
    mapping_id: int,
) -> dict | None:
    """Удалить маппинг в пределах компании; вернуть удалённую строку или None.

    Строка нужна api-server: по её пути он снимает категорию с товаров папки.
    Хэши лент не сбрасываются (см. set_target).
    """
    row = await pool.fetchrow(
        f"""
        DELETE FROM catalog_import.category_mappings
         WHERE id = $1 AND company_id = $2
        RETURNING {_MAPPING_COLS}
        """,
        mapping_id,
        company_id,
    )
    return dict(row) if row else None


async def retarget(
    pool: asyncpg.Pool,
    from_category_id: int,
    to_category_id: int,
    mapping_ids: list[int] | None = None,
) -> list[int]:
    """Перевести маппинги с `from_category_id` на `to_category_id` (слияние категорий).

    Двигается `target_category_id`. Возвращает id затронутых строк. Хэши
    фидов сбрасываются у компаний, чей `target` переехал, чтобы товары
    пере-разложились в новую категорию. Всё в одной транзакции.

    `mapping_ids` сужает выборку до перечисленных строк — это откат слияния:
    api-server помнит, что именно перенацелило объединение, и возвращает ровно
    их. Зеркальный вызов без списка утащил бы за собой и папки, которые на цель
    указывали всегда. Условие по `target_category_id` при этом остаётся: папку,
    перенацеленную человеком после слияния, откат трогать не должен.

    Список id — не «сколько строк»: по числу нельзя вернуть операцию назад, а
    откат слияния обещан бессрочный.
    """
    if from_category_id == to_category_id:
        return []
    if mapping_ids is not None and not mapping_ids:
        return []

    async with pool.acquire() as conn:
        async with conn.transaction():
            scope = "" if mapping_ids is None else " AND id = ANY($2::bigint[])"
            args: list = [from_category_id]
            if mapping_ids is not None:
                args.append(mapping_ids)

            target_companies = [
                row["company_id"]
                for row in await conn.fetch(
                    f"""
                    SELECT DISTINCT company_id
                      FROM catalog_import.category_mappings
                     WHERE target_category_id = $1{scope}
                    """,
                    *args,
                )
            ]
            rows = await conn.fetch(
                f"""
                UPDATE catalog_import.category_mappings
                   SET target_category_id = ${len(args) + 1},
                       updated_at = now()
                 WHERE target_category_id = $1{scope}
                RETURNING id
                """,
                *args,
                to_category_id,
            )
            await _reset_feed_hashes_for_companies(conn, target_companies)
    return [row["id"] for row in rows]

async def delete_stale_unmapped(
    pool: asyncpg.Pool,
    *,
    older_than_days: int,
) -> int:
    """Удаляет НЕсопоставленные пути, которых давно не видел ни один импорт.

    Пути засеваются на каждом импорте (`upsert_pending`) и живут вечно, поэтому
    после удаления фида его несопоставленные категории остаются в списке
    навсегда — компания видит десятки мёртвых строк и не может отличить их от
    живых. Живые пути обновляют `last_seen_at` на каждом синке, так что порог по
    нему безопасен.

    Сопоставленные (`target_category_id IS NOT NULL`) не трогаем никогда: они
    задают, куда лить товары, и пропажа маппинга молча увела бы товары в
    pending на следующем синке. Хэши фидов здесь тоже НЕ сбрасываем — удаление
    мёртвого пути ни на что в импорте не влияет, а сброс хэша вызвал бы
    бессмысленный полный переимпорт у всех компаний.

    Заодно уходят связи «путь ↔ источник» (`category_path_sources`), чьей папки
    больше нет — ни этим порогом, ни ручным удалением маппинга. Число в ответе
    — только удалённые папки.
    """
    async with pool.acquire() as conn, conn.transaction():
        status = await conn.execute(
            """
            DELETE FROM catalog_import.category_mappings
             WHERE target_category_id IS NULL
               AND (
                    last_seen_at IS NULL
                    OR last_seen_at < now() - make_interval(days => $1)
               )
            """,
            int(older_than_days),
        )
        await conn.execute(
            """
            DELETE FROM catalog_import.category_path_sources s
             WHERE NOT EXISTS (
                    SELECT 1 FROM catalog_import.category_mappings m
                     WHERE m.company_id = s.company_id
                       AND m.source_path_norm = s.source_path_norm
             )
            """
        )
    return int(status.rsplit(" ", 1)[-1] or 0)

async def touch_company_pending(
    pool: asyncpg.Pool,
    company_id: int,
    *,
    seen_at: datetime,
) -> int:
    """Отмечает несопоставленные пути компании как «всё ещё живые».

    Вызывается, когда синк пропущен по неизменившемуся хэшу: задача не
    создаётся, `upsert_pending` не выполняется — и у компании со стабильным
    каталогом (норма для зрелого фида) last_seen_at замирает навсегда. Без этого
    delete_stale_unmapped через свой порог снёс бы весь рабочий список
    сопоставления, а обратно пути не появились бы: фид-то не менялся.
    """
    status = await pool.execute(
        """
        UPDATE catalog_import.category_mappings
           SET last_seen_at = $2
         WHERE company_id = $1
           AND target_category_id IS NULL
           AND last_seen_at < $2
        """,
        company_id,
        seen_at,
    )
    return int(status.rsplit(" ", 1)[-1] or 0)
