"""Контент аккаунта: мягкое удаление сущностей и учёт снятых файлов.

Удаление аккаунта гасит не только сам аккаунт: товары, группы, проекты, статьи
и ролики помечаются удалёнными, а их файлы уходят из S3. Восстановление в
течение грейса возвращает и то, и другое.

**Отметка удаления — это метка времени аккаунта**, а не `now()`. В этом вся
механика возврата: строки, уже удалённые своей жизнью (товар, пропавший из
выгрузки поставщика; статья, которую автор убрал сам), несут другой
`deleted_at`, их никто не трогает, и восстановление аккаунта их не воскрешает.
Снимаем ровно то, что этой меткой и поставили. Отдельная колонка-признак для
этого не нужна: значение приходит из `mydb.users.deleted_at`, оно уникально с
точностью до микросекунды и уже хранится.

`is_active` не трогается ни при удалении, ни при возврате — снятый с публикации
товар должен остаться снятым после восстановления аккаунта.
"""
import asyncpg

from app.utils.logging import get_logger

logger = get_logger("repositories.account_content")

# Ссылки на файлы компании: фото товаров, логотип и фото услуг. Файлы роликов сюда не
# входят — они лежат под префиксом `video-posts/{id}/`, который сносится
# целиком (имена HLS-сегментов придумывает транскодер, в БД их нет).
_COMPANY_MEDIA_SQL = """
    SELECT DISTINCT url FROM (
        SELECT pi.image_url AS url
          FROM mydb.product_images pi
          JOIN mydb.products p ON p.id = pi.product_id
          JOIN mydb.productgroup pg ON pg.id = p.group_id
         WHERE pg.company_id = $1
        UNION ALL
        SELECT pi.thumbnail_url
          FROM mydb.product_images pi
          JOIN mydb.products p ON p.id = pi.product_id
          JOIN mydb.productgroup pg ON pg.id = p.group_id
         WHERE pg.company_id = $1
        UNION ALL
        SELECT c.logo FROM mydb.companies c WHERE c.id = $1
        UNION ALL
        SELECT c.logo_thumbnail FROM mydb.companies c WHERE c.id = $1
        UNION ALL
        SELECT img->>'url'
          FROM mydb.company_services s, jsonb_array_elements(s.images) img
         WHERE s.company_id = $1
        UNION ALL
        SELECT img->>'thumbnail_url'
          FROM mydb.company_services s, jsonb_array_elements(s.images) img
         WHERE s.company_id = $1
    ) t
    WHERE url IS NOT NULL AND url <> ''
"""

# Ссылки на файлы специалиста: фото проектов, планировки, обложки и картинки
# статей, аватар.
_SPECIALIST_MEDIA_SQL = """
    SELECT DISTINCT url FROM (
        SELECT pi.image_url AS url
          FROM mydb.project_images pi
          JOIN mydb.projects p ON p.id = pi.project_id
         WHERE p.specialist_id = $1
        UNION ALL
        SELECT pi.thumbnail_url
          FROM mydb.project_images pi
          JOIN mydb.projects p ON p.id = pi.project_id
         WHERE p.specialist_id = $1
        UNION ALL
        SELECT pp.file_url
          FROM mydb.project_plans pp
          JOIN mydb.projects p ON p.id = pp.project_id
         WHERE p.specialist_id = $1
        UNION ALL
        SELECT pp.thumbnail_url
          FROM mydb.project_plans pp
          JOIN mydb.projects p ON p.id = pp.project_id
         WHERE p.specialist_id = $1
        UNION ALL
        SELECT ai.image_url
          FROM mydb.article_images ai
          JOIN mydb.articles a ON a.id = ai.article_id
         WHERE a.specialist_id = $1
        UNION ALL
        SELECT ai.thumbnail_url
          FROM mydb.article_images ai
          JOIN mydb.articles a ON a.id = ai.article_id
         WHERE a.specialist_id = $1
        UNION ALL
        SELECT f.url
          FROM mydb.procurement_project_files f
          JOIN mydb.procurement_projects p ON p.id = f.project_id
         WHERE p.specialist_id = $1
        UNION ALL
        SELECT f.thumbnail_url
          FROM mydb.procurement_project_files f
          JOIN mydb.procurement_projects p ON p.id = f.project_id
         WHERE p.specialist_id = $1
        UNION ALL
        SELECT s.avatar FROM mydb.specialists s WHERE s.id = $1
        UNION ALL
        SELECT s.avatar_thumbnail FROM mydb.specialists s WHERE s.id = $1
    ) t
    WHERE url IS NOT NULL AND url <> ''
"""

# Кто ЕЩЁ ссылается на эти файлы. Ключи в бакете контент-адресные (sha256
# исходных байт), поэтому один объект может стоять за несколькими записями: два
# поставщика с одной и той же фотографией от производителя получают один ключ.
# Удалить его «вместе с аккаунтом» значило бы погасить картинку живому чужому
# товару, и обратно её вернёт только восстановление того аккаунта, которого
# никто не восстановит.
#
# Поэтому перед удалением каждая ссылка проверяется по всем таблицам, где в
# базе вообще лежат адреса файлов, и всё, на что ссылается кто-то снаружи
# аккаунта, остаётся в бакете.
#
# Снимки заказов (`orders.order_items.product_snapshot`) — полноправная ссылка:
# карточка товара в истории покупателя показывает картинку по адресу из снимка,
# и продавец, удаливший аккаунт, не должен превращать её в битую.
#
# Строки НЕ фильтруются по `deleted_at`: мягко удалённую запись может воскресить
# импорт, и объект ей понадобится живым. Дешевле сохранить лишний файл, чем
# потерять нужный; настоящих сирот подбирает scripts/cleanup_orphan_s3.py.
#
# Запрос читает таблицы целиком (индексов по URL нет и не нужно — ради одной
# фоновой операции на аккаунт их держать незачем).
#
# `$2::int IS NULL OR ...` в каждой ветке — не украшение: у аккаунта компании
# нет специалиста, и голое `specialist_id IS DISTINCT FROM NULL` выбросило бы из
# «чужих ссылок» ровно строки без специалиста, то есть админские проекты и
# статьи. Их картинки тогда уходили бы вместе с чужим аккаунтом.
_REFERENCED_ELSEWHERE_SQL = """
    SELECT DISTINCT url FROM (
        SELECT pi.image_url AS url
          FROM mydb.product_images pi
          JOIN mydb.products p ON p.id = pi.product_id
          JOIN mydb.productgroup pg ON pg.id = p.group_id
         WHERE ($2::int IS NULL OR pg.company_id IS DISTINCT FROM $2)
            AND pi.image_url = ANY($1::text[])
        UNION ALL
        SELECT pi.thumbnail_url
          FROM mydb.product_images pi
          JOIN mydb.products p ON p.id = pi.product_id
          JOIN mydb.productgroup pg ON pg.id = p.group_id
         WHERE ($2::int IS NULL OR pg.company_id IS DISTINCT FROM $2)
            AND pi.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT pi.image_url
          FROM mydb.project_images pi
          JOIN mydb.projects p ON p.id = pi.project_id
         WHERE ($3::int IS NULL OR p.specialist_id IS DISTINCT FROM $3)
            AND pi.image_url = ANY($1::text[])
        UNION ALL
        SELECT pi.thumbnail_url
          FROM mydb.project_images pi
          JOIN mydb.projects p ON p.id = pi.project_id
         WHERE ($3::int IS NULL OR p.specialist_id IS DISTINCT FROM $3)
            AND pi.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT pp.file_url
          FROM mydb.project_plans pp
          JOIN mydb.projects p ON p.id = pp.project_id
         WHERE ($3::int IS NULL OR p.specialist_id IS DISTINCT FROM $3)
            AND pp.file_url = ANY($1::text[])
        UNION ALL
        SELECT pp.thumbnail_url
          FROM mydb.project_plans pp
          JOIN mydb.projects p ON p.id = pp.project_id
         WHERE ($3::int IS NULL OR p.specialist_id IS DISTINCT FROM $3)
            AND pp.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT pf.url
          FROM mydb.procurement_project_files pf
          JOIN mydb.procurement_projects pp ON pp.id = pf.project_id
         WHERE ($3::int IS NULL OR pp.specialist_id IS DISTINCT FROM $3)
            AND pf.url = ANY($1::text[])
        UNION ALL
        SELECT pf.thumbnail_url
          FROM mydb.procurement_project_files pf
          JOIN mydb.procurement_projects pp ON pp.id = pf.project_id
         WHERE ($3::int IS NULL OR pp.specialist_id IS DISTINCT FROM $3)
            AND pf.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT ai.image_url
          FROM mydb.article_images ai
          JOIN mydb.articles a ON a.id = ai.article_id
         WHERE ($3::int IS NULL OR a.specialist_id IS DISTINCT FROM $3)
            AND ai.image_url = ANY($1::text[])
        UNION ALL
        SELECT ai.thumbnail_url
          FROM mydb.article_images ai
          JOIN mydb.articles a ON a.id = ai.article_id
         WHERE ($3::int IS NULL OR a.specialist_id IS DISTINCT FROM $3)
            AND ai.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT c.logo FROM mydb.companies c
         WHERE ($2::int IS NULL OR c.id IS DISTINCT FROM $2)
            AND c.logo = ANY($1::text[])
        UNION ALL
        SELECT c.logo_thumbnail FROM mydb.companies c
         WHERE ($2::int IS NULL OR c.id IS DISTINCT FROM $2)
            AND c.logo_thumbnail = ANY($1::text[])
        UNION ALL
        SELECT img->>'url'
          FROM mydb.company_services s, jsonb_array_elements(s.images) img
         WHERE ($2::int IS NULL OR s.company_id IS DISTINCT FROM $2)
            AND img->>'url' = ANY($1::text[])
        UNION ALL
        SELECT img->>'thumbnail_url'
          FROM mydb.company_services s, jsonb_array_elements(s.images) img
         WHERE ($2::int IS NULL OR s.company_id IS DISTINCT FROM $2)
            AND img->>'thumbnail_url' = ANY($1::text[])
        UNION ALL
        SELECT s.avatar FROM mydb.specialists s
         WHERE ($3::int IS NULL OR s.id IS DISTINCT FROM $3)
            AND s.avatar = ANY($1::text[])
        UNION ALL
        SELECT s.avatar_thumbnail FROM mydb.specialists s
         WHERE ($3::int IS NULL OR s.id IS DISTINCT FROM $3)
            AND s.avatar_thumbnail = ANY($1::text[])
        UNION ALL
        -- Своя позиция предложения комплектации: ссылка всегда, и для удаляемой компании тоже —
        -- предложение остаётся у дизайнера (принятое — в снимке сделки).
        SELECT f->>'url'
          FROM mydb.procurement_offer_items poi, jsonb_array_elements(poi.custom_files) f
         WHERE f->>'url' = ANY($1::text[])
        UNION ALL
        SELECT f->>'thumbnail_url'
          FROM mydb.procurement_offer_items poi, jsonb_array_elements(poi.custom_files) f
         WHERE f->>'thumbnail_url' = ANY($1::text[])
        UNION ALL
        -- Вложения обсуждения заявки: переписка остаётся у собеседника и после удаления
        -- аккаунта отправителя, как предложение остаётся у дизайнера.
        SELECT f->>'url'
          FROM mydb.procurement_request_messages prm, jsonb_array_elements(prm.files) f
         WHERE f->>'url' = ANY($1::text[])
        UNION ALL
        SELECT f->>'thumbnail_url'
          FROM mydb.procurement_request_messages prm, jsonb_array_elements(prm.files) f
         WHERE f->>'thumbnail_url' = ANY($1::text[])
        UNION ALL
        SELECT oi.product_snapshot->>'avatar_url'
          FROM orders.order_items oi
         WHERE oi.product_snapshot->>'avatar_url' = ANY($1::text[])
        UNION ALL
        SELECT cat.image_url FROM mydb.categories cat WHERE cat.image_url = ANY($1::text[])
        UNION ALL
        SELECT cat.thumbnail_url FROM mydb.categories cat
         WHERE cat.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT r.image_url FROM mydb.rooms r WHERE r.image_url = ANY($1::text[])
        UNION ALL
        SELECT r.thumbnail_url FROM mydb.rooms r WHERE r.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT m.url FROM support.media m WHERE m.url = ANY($1::text[])
        UNION ALL
        SELECT m.thumbnail_url FROM support.media m WHERE m.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT fm.url FROM support.app_feedback_media fm WHERE fm.url = ANY($1::text[])
        UNION ALL
        SELECT fm.thumbnail_url FROM support.app_feedback_media fm
         WHERE fm.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT gp.image_url FROM customer.generated_photos gp
         WHERE gp.image_url = ANY($1::text[])
        UNION ALL
        SELECT gp.thumbnail_url FROM customer.generated_photos gp
         WHERE gp.thumbnail_url = ANY($1::text[])
        UNION ALL
        SELECT gp.source_url FROM customer.generated_photos gp
         WHERE gp.source_url = ANY($1::text[])
        UNION ALL
        SELECT bap.before_image_url FROM ai.before_after_photos bap
         WHERE bap.before_image_url = ANY($1::text[])
        UNION ALL
        SELECT bap.after_image_url FROM ai.before_after_photos bap
         WHERE bap.after_image_url = ANY($1::text[])
        UNION ALL
        SELECT bt.image_url FROM ai.building_types bt WHERE bt.image_url = ANY($1::text[])
        UNION ALL
        SELECT ps.image_url FROM ai.photo_styles ps WHERE ps.image_url = ANY($1::text[])
        UNION ALL
        SELECT pp.image_url FROM ai.photo_generation_presets pp
         WHERE pp.image_url = ANY($1::text[])
        UNION ALL
        SELECT pl.image_url FROM ai.photo_generation_project_placeholders pl
         WHERE pl.image_url = ANY($1::text[])
    ) t
    WHERE url IS NOT NULL
"""


class AccountContentRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    # --- Мягкое удаление и возврат сущностей -------------------------------

    async def soft_delete_company_content(self, company_id: int, deleted_at) -> dict[str, int]:
        """Пометить удалёнными товары и ролики компании.

        Группы (`productgroup`) намеренно не трогаются: триггер
        `tr_prevent_soft_delete_productgroup_with_products` (миграция 026)
        запрещает ставить группе `deleted_at`, пока в ней есть строки товаров —
        любые, включая уже удалённые. Это тот же инвариант, по которому живёт
        импорт: `delete_missing` помечает товары, а группа остаётся, и
        вернувшийся артикул воскресает внутри неё.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                products = await conn.execute(
                    """
                    UPDATE mydb.products p SET deleted_at = $2
                      FROM mydb.productgroup pg
                     WHERE pg.id = p.group_id AND pg.company_id = $1
                       AND p.deleted_at IS NULL
                    """,
                    company_id, deleted_at,
                )
                videos = await conn.execute(
                    """
                    UPDATE mydb.video_posts SET deleted_at = $2
                     WHERE author_type = 'company' AND author_id = $1
                       AND deleted_at IS NULL
                    """,
                    company_id, deleted_at,
                )
        return {
            "products": _affected(products),
            "video_posts": _affected(videos),
        }

    async def soft_delete_specialist_content(
        self, specialist_id: int, deleted_at
    ) -> dict[str, int]:
        """Пометить удалёнными проекты, статьи и ролики специалиста."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                projects = await conn.execute(
                    """
                    UPDATE mydb.projects SET deleted_at = $2
                     WHERE specialist_id = $1 AND deleted_at IS NULL
                    """,
                    specialist_id, deleted_at,
                )
                articles = await conn.execute(
                    """
                    UPDATE mydb.articles SET deleted_at = $2
                     WHERE specialist_id = $1 AND deleted_at IS NULL
                    """,
                    specialist_id, deleted_at,
                )
                videos = await conn.execute(
                    """
                    UPDATE mydb.video_posts SET deleted_at = $2
                     WHERE author_type = 'specialist' AND author_id = $1
                       AND deleted_at IS NULL
                    """,
                    specialist_id, deleted_at,
                )
                # Открытые заявки не отменяются: формула видимости скрывает их по
                # удалённому владельцу, а восстановление возвращает всё как было.
                procurement = await conn.execute(
                    """
                    UPDATE mydb.procurement_projects SET deleted_at = $2
                     WHERE specialist_id = $1 AND deleted_at IS NULL
                    """,
                    specialist_id, deleted_at,
                )
        return {
            "projects": _affected(projects),
            "articles": _affected(articles),
            "video_posts": _affected(videos),
            "procurement_projects": _affected(procurement),
        }

    async def restore_company_content(self, company_id: int, deleted_at) -> dict[str, int]:
        """Снять ровно ту отметку, которую поставило удаление аккаунта."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                products = await conn.execute(
                    """
                    UPDATE mydb.products p SET deleted_at = NULL
                      FROM mydb.productgroup pg
                     WHERE pg.id = p.group_id AND pg.company_id = $1
                       AND p.deleted_at = $2
                    """,
                    company_id, deleted_at,
                )
                videos = await conn.execute(
                    """
                    UPDATE mydb.video_posts SET deleted_at = NULL
                     WHERE author_type = 'company' AND author_id = $1
                       AND deleted_at = $2
                    """,
                    company_id, deleted_at,
                )
        return {
            "products": _affected(products),
            "video_posts": _affected(videos),
        }

    async def restore_specialist_content(
        self, specialist_id: int, deleted_at
    ) -> dict[str, int]:
        """Снять ровно ту отметку, которую поставило удаление аккаунта."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                projects = await conn.execute(
                    """
                    UPDATE mydb.projects SET deleted_at = NULL
                     WHERE specialist_id = $1 AND deleted_at = $2
                    """,
                    specialist_id, deleted_at,
                )
                articles = await conn.execute(
                    """
                    UPDATE mydb.articles SET deleted_at = NULL
                     WHERE specialist_id = $1 AND deleted_at = $2
                    """,
                    specialist_id, deleted_at,
                )
                videos = await conn.execute(
                    """
                    UPDATE mydb.video_posts SET deleted_at = NULL
                     WHERE author_type = 'specialist' AND author_id = $1
                       AND deleted_at = $2
                    """,
                    specialist_id, deleted_at,
                )
                procurement = await conn.execute(
                    """
                    UPDATE mydb.procurement_projects SET deleted_at = NULL
                     WHERE specialist_id = $1 AND deleted_at = $2
                    """,
                    specialist_id, deleted_at,
                )
        return {
            "projects": _affected(projects),
            "articles": _affected(articles),
            "video_posts": _affected(videos),
            "procurement_projects": _affected(procurement),
        }

    # --- Файлы -------------------------------------------------------------

    async def company_media_urls(self, company_id: int) -> list[str]:
        rows = await self.pool.fetch(_COMPANY_MEDIA_SQL, company_id)
        return [r["url"] for r in rows]

    async def specialist_media_urls(self, specialist_id: int) -> list[str]:
        rows = await self.pool.fetch(_SPECIALIST_MEDIA_SQL, specialist_id)
        return [r["url"] for r in rows]

    async def video_post_ids(self, author_type: str, author_id: int) -> list[int]:
        rows = await self.pool.fetch(
            """
            SELECT id FROM mydb.video_posts
             WHERE author_type = $1 AND author_id = $2
             ORDER BY id
            """,
            author_type, author_id,
        )
        return [r["id"] for r in rows]

    async def referenced_elsewhere(
        self,
        urls: list[str],
        company_id: int | None,
        specialist_id: int | None,
    ) -> set[str]:
        """Какие из этих ссылок держит кто-то, кроме самого аккаунта."""
        if not urls:
            return set()
        rows = await self.pool.fetch(
            _REFERENCED_ELSEWHERE_SQL, urls, company_id, specialist_id
        )
        return {r["url"] for r in rows}

    # --- Манифест удалённого из S3 ----------------------------------------

    async def record_deleted_objects(self, user_id: int, entries: list[dict]) -> int:
        """Запомнить delete-marker'ы, чтобы восстановление могло их снять."""
        if not entries:
            return 0
        await self.pool.executemany(
            """
            INSERT INTO mydb.s3_deleted_objects
                (user_id, object_key, delete_marker_version_id)
            VALUES ($1, $2, $3)
            """,
            [
                (user_id, e["key"], e.get("delete_marker_version_id"))
                for e in entries
            ],
        )
        return len(entries)

    async def pending_deleted_objects(self, user_id: int) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            """
            SELECT id, object_key, delete_marker_version_id
              FROM mydb.s3_deleted_objects
             WHERE user_id = $1 AND restored_at IS NULL
             ORDER BY id
            """,
            user_id,
        )

    async def mark_objects_restored(self, ids: list[int]) -> int:
        if not ids:
            return 0
        res = await self.pool.execute(
            """
            UPDATE mydb.s3_deleted_objects SET restored_at = NOW()
             WHERE id = ANY($1::bigint[]) AND restored_at IS NULL
            """,
            ids,
        )
        return _affected(res)

    async def forget_deleted_objects(self, user_id: int) -> int:
        """Забыть манифест: грейс истёк, возвращать уже нечего."""
        res = await self.pool.execute(
            "DELETE FROM mydb.s3_deleted_objects WHERE user_id = $1", user_id
        )
        return _affected(res)


def _affected(status: str) -> int:
    """Число строк из статуса asyncpg («UPDATE 12»)."""
    try:
        return int(str(status).rsplit(" ", 1)[-1])
    except (ValueError, AttributeError):
        return 0
