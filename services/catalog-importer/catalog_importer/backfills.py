"""Бэкфиллы, которые нельзя выразить SQL-миграцией.

Запускаются после SQL-миграций, под тем же advisory-локом, и обязаны быть
идемпотентными: на каждом деплое они выполняются заново.
"""

from __future__ import annotations

import logging

import asyncpg

from catalog_importer.services.feed_url import PERSONAL_FORKS, normalize_feed_url

log = logging.getLogger("catalog_importer.backfills")


async def normalize_feed_source_urls(
    conn: asyncpg.Connection,
    *,
    company_id: int | None = None,
) -> tuple[int, int]:
    """Приводит `feed_sources.url` к каноническому виду, схлопывая дубли.

    Зачем: `UNIQUE (company_id, url)` сравнивает строки побайтово, а ссылка
    Tilda несёт кэш-бастер `c=<timestamp>`. Нормализация на записи защищает
    только новые строки: если старая запись лежит в БД сырой, повторное
    добавление того же раздела даёт короткий канонический URL, он со старой
    сырой строкой не совпадает — и дубль спокойно создаётся. Пока старые URL не
    приведены к канону, защита от дублей дырявая.

    При схлопывании выживает запись с самой свежей синхронизацией. Её набор SKU
    пополняется набором проигравших ДО удаления: строки одного раздела, наборы
    совпадают, но если бы выживший ещё ни разу не синкался, объединение для
    delete_missing временно потеряло бы эти SKU — и соседний фид удалил бы
    товары как «пропавшие».

    `company_id` сужает бэкфилл до одной компании: миграция гоняет его по всем,
    а тесты и точечный ремонт — по своей, не трогая чужие фиды в общей БД.

    Возвращает (сколько URL переписано, сколько дублей удалено).
    """
    rows = await conn.fetch(
        """
        SELECT id, company_id, url, importer_slug, last_sync_at, created_at
          FROM catalog_import.feed_sources
         WHERE $1::int IS NULL OR company_id = $1
        """,
        company_id,
    )

    # Ключ включает importer_slug: один и тот же URL с разными парсерами —
    # это законный случай ручного переопределения, а не дубль.
    groups: dict[tuple[int, str, str], list[asyncpg.Record]] = {}
    for row in rows:
        canonical = normalize_feed_url(row["url"], row["importer_slug"])
        groups.setdefault(
            (row["company_id"], canonical, row["importer_slug"]), []
        ).append(row)

    updated = 0
    removed = 0

    for (_company_id, canonical, _slug), members in groups.items():
        # Победитель: последний синхронизированный, при равенстве — созданный позже.
        members.sort(
            key=lambda r: (
                r["last_sync_at"] is not None,
                r["last_sync_at"],
                r["created_at"],
            ),
            reverse=True,
        )
        winner, losers = members[0], members[1:]

        for loser in losers:
            await conn.execute(
                """
                INSERT INTO catalog_import.feed_source_skus (feed_source_id, sku)
                SELECT $1, sku
                  FROM catalog_import.feed_source_skus
                 WHERE feed_source_id = $2
                ON CONFLICT DO NOTHING
                """,
                winner["id"],
                loser["id"],
            )
            await conn.execute(
                "DELETE FROM catalog_import.feed_sources WHERE id = $1",
                loser["id"],
            )
            removed += 1
            log.info(
                "backfill: удалён дубль фида %s (остался %s) для %s",
                loser["id"],
                winner["id"],
                canonical,
            )

        if winner["url"] != canonical:
            await conn.execute(
                """
                UPDATE catalog_import.feed_sources
                   SET url = $2, updated_at = now()
                 WHERE id = $1
                """,
                winner["id"],
                canonical,
            )
            updated += 1

    return updated, removed


async def apply_personal_forks(
    conn: asyncpg.Connection,
    *,
    company_id: int | None = None,
) -> int:
    """Переводит фиды на покомпанийный форк, если он выдан компании.

    Подмена парсера при создании фида (`_apply_company_fork`) защищает только
    новые строки, а обычный порядок обратный: компания заводит фиды, потом
    админ выдаёт ей форк. Без этого бэкфилла такие фиды навсегда остаются на
    базовом парсере, а сменить им слаг нечем — `FeedSourceUpdate` его не
    отдаёт, и единственным способом было бы удалить и завести фид заново.

    Сбрасываем `last_feed_hash`: иначе ближайший синк увидит неизменившийся
    файл, пропустит его как `skipped_unchanged`, и новый парсер не запустится
    до первой правки каталога у поставщика. Ровно та же причина, по которой
    сбрасывает хэши `retarget` (перенос сопоставлений в другую категорию).
    Одноразовые сбросы сюда не кладутся — бэкфилл гоняется на каждом деплое;
    для них миграция (как `028_reset_feed_hashes_for_folder_assignment.sql`).

    Обратную подмену (форк → базовый после отзыва доступа) НЕ делаем: отзыв прав
    редок и осмыслен, а тихо переключить компанию на другой разбор каталога
    страшнее, чем оставить как есть — `_check_personal_feed_access` откажет при
    следующей правке фида и это станет видно.
    """
    if not PERSONAL_FORKS:
        return 0

    total = 0
    for fork, base in PERSONAL_FORKS.items():
        rows = await conn.fetch(
            """
            UPDATE catalog_import.feed_sources f
               SET importer_slug = $1,
                   last_feed_hash = NULL,
                   updated_at = now()
             WHERE f.importer_slug = $2
               AND ($3::bigint IS NULL OR f.company_id = $3)
               AND EXISTS (
                   SELECT 1
                     FROM catalog_import.company_importer_access a
                    WHERE a.company_id = f.company_id
                      AND a.importer_slug = $1
               )
            RETURNING f.id
            """,
            fork,
            base,
            company_id,
        )
        if rows:
            log.info(
                "backfill feed_sources.importer_slug: %s → %s, строк %d",
                base,
                fork,
                len(rows),
            )
        total += len(rows)
    return total


async def run_backfills(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        updated, removed = await normalize_feed_source_urls(conn)
        await apply_personal_forks(conn)
    if updated or removed:
        log.info(
            "backfill feed_sources.url: нормализовано %d, удалено дублей %d",
            updated,
            removed,
        )
