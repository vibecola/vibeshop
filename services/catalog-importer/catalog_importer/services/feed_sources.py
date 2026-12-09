from __future__ import annotations

import json
from datetime import datetime, timedelta
from uuid import UUID

import asyncpg

# Состояние источника. Осталось одно: ACTIVE. Второе, PENDING_PARSER, ушло
# вместе с заявками на разбор — колонка и её CHECK остались в базе (миграции
# 022 и 026), а кода, который заводит источник не активным, больше нет.
ACTIVE = "active"

_FEED_COLS = (
    "id, company_id, url, raw_url, title, importer_slug, interval_hours, enabled, delete_missing, "
    "state, rules, "
    "last_sync_at, next_sync_at, last_feed_hash, last_sync_status, last_sync_error, "
    "last_job_id, sync_requested_at, consecutive_failures, failing_since, account_deleted_at, "
    "created_at, updated_at"
)

# Сколько строк последнего импорта не доехало из-за несопоставленных категорий.
# Читаем из stats последней задачи, а не держим копию в feed_sources: значение
# уже есть в jobs, а дубль пришлось бы синхронизировать при каждом изменении
# статуса. Нужно, чтобы карточка фида не выглядела «ок» при нуле загруженных
# товаров — раньше это было видно только запросом в БД.
_PENDING_CATEGORY_COL = """
    COALESCE(
        (SELECT (j.stats->>'skipped_pending_category')::int
           FROM catalog_import.jobs j
          WHERE j.id = feed_sources.last_job_id),
        0
    ) AS pending_category_count
"""

# Почему строки не разобрались: сгруппированные причины последней задачи
# (`[{reason, count, samples}]`, см. workers/pipeline/parse_reasons.py).
# Читаем из stats той же задачи и по той же причине, что pending_category_count:
# значение уже есть в jobs, копия в feed_sources требовала бы синхронизации.
#
# Без этого компания видела только «Не удалось распарсить ни одной строки», а
# «у 144 товаров нет цены» лежало в jobs.stats, куда попасть можно лишь
# запросом в БД — то есть причина была известна системе и неизвестна тому
# единственному, кто может её починить.
_PARSE_REASONS_COL = """
    COALESCE(
        (SELECT j.stats->'parse_reasons'
           FROM catalog_import.jobs j
          WHERE j.id = feed_sources.last_job_id),
        '[]'::jsonb
    ) AS parse_reasons
"""

# Поля, которые разрешено менять через update().
_UPDATABLE_FIELDS = (
    "url",
    "raw_url",
    "title",
    "interval_hours",
    "enabled",
    "delete_missing",
    "importer_slug",
    # Соглашение магазина, а не формат: меняется галочкой, а не выкладкой.
    "rules",
)


def _normalize(row) -> dict | None:
    """Строка источника в dict; jsonb-колонки разворачиваем в python-объекты.

    asyncpg отдаёт jsonb строкой, если для типа не зарегистрирован кодек, —
    а в ответ API это поле должно уехать списком, а не текстом JSON.
    """
    if row is None:
        return None
    data = dict(row)
    if "parse_reasons" in data:
        data["parse_reasons"] = _as_reasons(data["parse_reasons"])
    if "rules" in data:
        data["rules"] = _as_rules(data["rules"])
    return data


def _as_rules(value) -> dict:
    """Правила источника объектом. Пустой объект — «ничего особенного»."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _as_reasons(value) -> list[dict]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


async def create(
    pool: asyncpg.Pool,
    *,
    company_id: int,
    url: str,
    interval_hours: int,
    importer_slug: str = "yml",
    delete_missing: bool = True,
    enabled: bool = True,
    raw_url: str | None = None,
    title: str | None = None,
    rules: dict | None = None,
) -> dict:
    row = await pool.fetchrow(
        f"""
        INSERT INTO catalog_import.feed_sources
            (company_id, url, raw_url, title, importer_slug,
             interval_hours, delete_missing, enabled, state, rules, next_sync_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, now())
        RETURNING {_FEED_COLS}
        """,
        company_id,
        url,
        raw_url or url,
        title,
        importer_slug,
        interval_hours,
        delete_missing,
        enabled,
        ACTIVE,
        json.dumps(rules or {}),
    )
    return _normalize(row)


async def get(pool: asyncpg.Pool, feed_source_id: UUID) -> dict | None:
    row = await pool.fetchrow(
        f"""
        SELECT {_FEED_COLS}, {_PENDING_CATEGORY_COL}, {_PARSE_REASONS_COL}
          FROM catalog_import.feed_sources
         WHERE id = $1
        """,
        feed_source_id,
    )
    return _normalize(row)


async def list_by_company(pool: asyncpg.Pool, company_id: int) -> list[dict]:
    rows = await pool.fetch(
        f"""
        SELECT {_FEED_COLS}, {_PENDING_CATEGORY_COL}, {_PARSE_REASONS_COL}
          FROM catalog_import.feed_sources
         WHERE company_id = $1
         ORDER BY created_at DESC
        """,
        company_id,
    )
    return [_normalize(row) for row in rows]


async def delete(pool: asyncpg.Pool, feed_source_id: UUID) -> bool:
    """Удалить источник вместе с папками очереди, которые приносил только он.

    Без второго шага несопоставленные папки удалённой ленты висели в очереди
    ещё 30 дней и звали компанию разметить то, чего у неё больше нет. Решение
    принимается до удаления строки, в одной транзакции: после неё связи
    источника уходят каскадом, и понять, чьи это были папки, уже нельзя.
    """
    # Импорт здесь, а не наверху: `category_mappings` — соседний модуль того же
    # слоя, и связь нужна одной этой функции.
    from catalog_importer.services import category_mappings

    async with pool.acquire() as conn, conn.transaction():
        company_id = await conn.fetchval(
            "SELECT company_id FROM catalog_import.feed_sources WHERE id = $1 FOR UPDATE",
            feed_source_id,
        )
        if company_id is None:
            return False
        await category_mappings.delete_unmapped_seen_only_by(
            conn, company_id, feed_source_id
        )
        status = await conn.execute(
            "DELETE FROM catalog_import.feed_sources WHERE id = $1",
            feed_source_id,
        )
    return status.endswith(" 1")


async def update(pool: asyncpg.Pool, feed_source_id: UUID, **fields) -> dict | None:
    updates = {k: v for k, v in fields.items() if k in _UPDATABLE_FIELDS}
    if not updates:
        return await get(pool, feed_source_id)

    set_parts = []
    values: list = []
    for idx, (key, value) in enumerate(updates.items(), start=2):
        if key == "rules":
            # asyncpg не приводит dict к jsonb сам: нужен текст и явный каст.
            set_parts.append(f"{key} = ${idx}::jsonb")
            values.append(json.dumps(value or {}))
        else:
            set_parts.append(f"{key} = ${idx}")
            values.append(value)
    set_clause = ", ".join([*set_parts, "updated_at = now()"])

    row = await pool.fetchrow(
        f"""
        UPDATE catalog_import.feed_sources
           SET {set_clause}
         WHERE id = $1
        RETURNING {_FEED_COLS}
        """,
        feed_source_id,
        *values,
    )
    return _normalize(row)


async def due_for_sync(pool: asyncpg.Pool) -> list[dict]:
    rows = await pool.fetch(
        f"""
        SELECT {_FEED_COLS}
          FROM catalog_import.feed_sources
         WHERE state = 'active'
           AND account_deleted_at IS NULL
           AND ((enabled AND (next_sync_at IS NULL OR next_sync_at <= now()))
                OR sync_requested_at IS NOT NULL)
         ORDER BY sync_requested_at NULLS LAST, next_sync_at NULLS FIRST
        """
    )
    return [dict(row) for row in rows]


async def suspend_for_company(pool: asyncpg.Pool, company_id: int) -> int:
    """Остановить все фиды компании: её аккаунт удалён (миграция 034).

    `enabled` не трогается — см. миграцию: отметка отдельная, чтобы
    восстановление вернуло каждому фиду его собственное состояние. Отметка
    закрывает и ручную просьбу о синхронизации (`sync_requested_at`): она
    переживёт паузу и сработает после возврата аккаунта.

    Повторный вызов время первой остановки не переписывает. Возвращает число
    фидов, остановленных этим вызовом.
    """
    result = await pool.execute(
        """
        UPDATE catalog_import.feed_sources
           SET account_deleted_at = now(), updated_at = now()
         WHERE company_id = $1 AND account_deleted_at IS NULL
        """,
        company_id,
    )
    return int(result.rsplit(" ", 1)[-1] or 0)


async def purge_for_company(pool: asyncpg.Pool, company_id: int) -> dict[str, int]:
    """Снести фиды компании и её сопоставление папок: аккаунт удалён окончательно.

    Месяц на восстановление истёк, возвращать нечего, а в строке фида лежит
    адрес выгрузки поставщика — иногда с ключом доступа прямо в ссылке.
    Наборы артикулов и связи «источник → папка» уходят каскадом за фидом;
    сопоставление папок и связи ручных загрузок (у них `feed_source_id` пуст)
    привязаны к компании и удаляются явно.

    История задач (`jobs`, `import_deletions`) остаётся намеренно: она ничего
    не запускает и нужна, чтобы понять, что импорт делал с каталогом.
    Повторный вызов безвреден.
    """
    async with pool.acquire() as conn, conn.transaction():
        paths = await conn.execute(
            "DELETE FROM catalog_import.category_path_sources WHERE company_id = $1", company_id
        )
        mappings = await conn.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1", company_id
        )
        feeds = await conn.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )

    def count(tag: str) -> int:
        return int(tag.rsplit(" ", 1)[-1] or 0)

    return {
        "feeds": count(feeds),
        "category_mappings": count(mappings),
        "category_paths": count(paths),
    }


async def resume_for_company(pool: asyncpg.Pool, company_id: int) -> int:
    """Снять остановку с фидов компании: аккаунт восстановлен.

    Включённые фиды планировщик подхватит на ближайшем тике (их `next_sync_at`
    за время паузы давно наступил), выключенные останутся выключенными.
    """
    result = await pool.execute(
        """
        UPDATE catalog_import.feed_sources
           SET account_deleted_at = NULL, updated_at = now()
         WHERE company_id = $1 AND account_deleted_at IS NOT NULL
        """,
        company_id,
    )
    return int(result.rsplit(" ", 1)[-1] or 0)


async def request_sync_now(pool: asyncpg.Pool, feed_source_id: UUID) -> dict | None:
    """Persist a manual sync request and force content re-validation.

    The scheduler also sees requests for disabled one-shot sources. Clearing the
    previous hash preserves the old ``force=True`` behaviour without doing slow
    network I/O in the API process.
    """
    row = await pool.fetchrow(
        f"""
        UPDATE catalog_import.feed_sources
           SET sync_requested_at = now(),
               last_feed_hash = NULL,
               last_sync_status = 'queued',
               last_sync_error = NULL,
               updated_at = now()
         WHERE id = $1
        RETURNING {_FEED_COLS}
        """,
        feed_source_id,
    )
    return _normalize(row)


async def mark_downloading(pool: asyncpg.Pool, feed_source_id: UUID) -> None:
    """Планировщик взял источник и качает выгрузку.

    До этого статуса скачивание было невидимо: `running` ставится только когда
    файл уже скачан и задача заведена, а Tilda с десятком срезов или 112 МБ
    Transistor качаются минутами. Всё это время карточка показывала либо
    прошлый результат, либо безликое «Синхронизация». Любой выход из скачивания
    перезаписывает статус (`mark_synced`/`mark_retry`), а прерванное перезапуском
    подбирает `requeue_interrupted_downloads`.
    """
    await pool.execute(
        """
        UPDATE catalog_import.feed_sources
           SET last_sync_status = 'downloading',
               last_sync_error = NULL,
               updated_at = now()
         WHERE id = $1
        """,
        feed_source_id,
    )


async def requeue_interrupted_downloads(pool: asyncpg.Pool) -> int:
    """Вернуть в очередь скачивания, оборванные перезапуском воркера.

    Зовётся лидером в момент взятия лока: лок один на весь планировщик, значит
    всё, что в этот момент числится `downloading`, качал прежний лидер, и его
    уже нет. Без этого карточка вечно говорила бы «Получаем товары», а
    `next_sync_at` при этом уже сдвинут на интервал вперёд. Ставим просьбу о
    синке, а не просто статус: иначе источник ждал бы следующего интервала.
    """
    status = await pool.execute(
        """
        UPDATE catalog_import.feed_sources
           SET last_sync_status = 'queued',
               sync_requested_at = COALESCE(sync_requested_at, now()),
               updated_at = now()
         WHERE last_sync_status = 'downloading'
        """
    )
    return int(status.rsplit(" ", 1)[-1] or 0)


async def clear_sync_request(
    pool: asyncpg.Pool,
    feed_source_id: UUID,
    requested_at: datetime,
) -> None:
    """Clear only the request this scheduler run actually observed.

    If the user clicks again while a download is running, the newer timestamp is
    left intact and will cause another scheduler pass.
    """
    await pool.execute(
        """
        UPDATE catalog_import.feed_sources
           SET sync_requested_at = NULL,
               updated_at = now()
         WHERE id = $1
           AND sync_requested_at = $2
        """,
        feed_source_id,
        requested_at,
    )


async def mark_synced(
    pool: asyncpg.Pool,
    feed_source_id: UUID,
    *,
    status: str,
    error: str | None = None,
    feed_hash: str | None = None,
    job_id: UUID | None = None,
    interval_hours: int,
) -> dict | None:
    row = await pool.fetchrow(
        f"""
        UPDATE catalog_import.feed_sources
           SET last_sync_at = now(),
               last_sync_status = $2,
               last_sync_error = $3,
               -- Упавшая задача забывает отпечаток. Он пишется при постановке
               -- задачи, до её исхода, и значит «это содержимое уже загружено».
               -- Оставь его после падения — на следующем синке тот же файл уйдёт
               -- в `skipped_unchanged`, и фид не попробует снова, пока поставщик
               -- не поменяет каталог. Сбой скачивания (задачи нет, `job_id`
               -- пуст) отпечаток не трогает: о содержимом он ничего не говорит.
               last_feed_hash = CASE
                   WHEN $2 = 'failed' AND $5::uuid IS NOT NULL THEN NULL
                   ELSE COALESCE($4, last_feed_hash)
               END,
               last_job_id = COALESCE($5, last_job_id),
               next_sync_at = now() + ($6 || ' hours')::interval,
               -- Считаем ПОДРЯД: любая удачная синхронизация прощает всё, что
               -- было до неё. Иначе ночь, когда лежал сервер поставщика,
               -- копилась бы до заявки наравне с мёртвой ссылкой.
               consecutive_failures = CASE
                   WHEN $2 = 'failed' THEN consecutive_failures + 1
                   ELSE 0
               END,
               -- Начало полосы, а не её длина: сколько она уже длится, решает
               -- тот, кто смотрит, и по часам, а не по числу попыток.
               failing_since = CASE
                   WHEN $2 = 'failed' THEN COALESCE(failing_since, now())
                   ELSE NULL
               END,
               updated_at = now()
         WHERE id = $1
        RETURNING {_FEED_COLS}
        """,
        feed_source_id,
        status,
        error,
        feed_hash,
        job_id,
        str(interval_hours),
    )
    return _normalize(row)


async def mark_retry(
    pool: asyncpg.Pool,
    feed_source_id: UUID,
    *,
    error: str,
    retry_in: timedelta,
) -> dict | None:
    """Временная ошибка скачивания: след в источнике и отступ до повтора.

    Раньше эта ветка не писала в строку ничего, только возвращала источник в
    «созревшие». Повтор шёл каждый тик, а компания видела «Ещё не обновлялось»
    и не знала, что мы сутки не можем открыть её ссылку: беда была известна
    логам и неизвестна единственному, кто может её починить.

    Отличается от `mark_synced` не полями, а тем, чего не делает: не двигает
    `next_sync_at` на полный интервал. Отступ приходит готовым от планировщика
    — он и решает политику повторов, а здесь только запись.
    """
    row = await pool.fetchrow(
        f"""
        UPDATE catalog_import.feed_sources
           SET last_sync_at = now(),
               last_sync_status = 'failed',
               last_sync_error = $2,
               consecutive_failures = consecutive_failures + 1,
               failing_since = COALESCE(failing_since, now()),
               next_sync_at = now() + $3::interval,
               updated_at = now()
         WHERE id = $1
        RETURNING {_FEED_COLS}
        """,
        feed_source_id,
        error,
        retry_in,
    )
    return _normalize(row)


async def set_next_sync_at(
    pool: asyncpg.Pool,
    feed_source_id: UUID,
    when: datetime | None,
) -> None:
    await pool.execute(
        """
        UPDATE catalog_import.feed_sources
           SET next_sync_at = $2,
               updated_at = now()
         WHERE id = $1
        """,
        feed_source_id,
        when,
    )
