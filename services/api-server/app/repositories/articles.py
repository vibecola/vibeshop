"""Доступ к данным статей специалистов.

JSONB-кодек зарегистрирован в app.database.init_db, поэтому content
передаётся и возвращается обычным dict — json.dumps/loads не нужны.
"""

import asyncpg

from app.utils.company_discount import apply_company_discount
from app.utils.logging import get_logger
from app.utils.project_product_sql import public_project_product_sql

logger = get_logger("repositories.articles")

# Общий набор колонок статьи + URL обложки одним JOIN'ом
_ARTICLE_SELECT = """
    a.id,
    a.specialist_id,
    a.author_name,
    a.created_by_admin,
    a.title,
    a.excerpt,
    a.content,
    a.cover_image_id,
    ci.image_url AS cover_url,
    a.is_published,
    a.published_at,
    a.views_count,
    a.reading_minutes,
    a.created_at,
    a.updated_at
"""

_ARTICLE_FROM = """
    FROM mydb.articles a
    LEFT JOIN mydb.article_images ci ON ci.id = a.cover_image_id
"""


class ArticleRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # --- Специалист ---

    async def get_specialist_by_user_id(self, user_id: int) -> dict | None:
        """Получить запись специалиста по user_id. None, если не найдена или удалена."""
        row = await self.pool.fetchrow(
            """
            SELECT id, user_id
            FROM mydb.specialists
            WHERE user_id = $1 AND deleted_at IS NULL
            """,
            user_id,
        )
        return dict(row) if row else None

    async def get_specialist_by_id(self, specialist_id: int) -> dict | None:
        """Специалист-получатель при передаче статьи. None, если нет или удалён."""
        row = await self.pool.fetchrow(
            """
            SELECT id, full_name
            FROM mydb.specialists
            WHERE id = $1 AND deleted_at IS NULL
            """,
            specialist_id,
        )
        return dict(row) if row else None

    # --- Чтение ---

    async def count_by_specialist(self, specialist_id: int) -> int:
        """
        Число живых статей специалиста — только для проверки лимита при создании.

        Списка статей здесь нет намеренно: кабинет читает их из Typesense.
        """
        return await self.pool.fetchval(
            """
            SELECT COUNT(*) FROM mydb.articles
            WHERE specialist_id = $1 AND deleted_at IS NULL
            """,
            specialist_id,
        )

    async def get_by_id(self, article_id: int) -> dict | None:
        """Статья по ID (любой статус, без учёта владельца). None, если удалена."""
        row = await self.pool.fetchrow(
            f"""
            SELECT {_ARTICLE_SELECT}
            {_ARTICLE_FROM}
            WHERE a.id = $1 AND a.deleted_at IS NULL
            """,
            article_id,
        )
        return dict(row) if row else None

    async def get_published(self, article_id: int) -> dict | None:
        """Опубликованная статья вместе с карточкой автора (публичный доступ)."""
        row = await self.pool.fetchrow(
            f"""
            SELECT {_ARTICLE_SELECT},
                   s.full_name AS specialist_name,
                   COALESCE(NULLIF(s.avatar_thumbnail, ''), s.avatar) AS specialist_avatar
            {_ARTICLE_FROM}
            LEFT JOIN mydb.specialists s
                ON s.id = a.specialist_id AND s.deleted_at IS NULL AND s.is_published
            WHERE a.id = $1 AND a.deleted_at IS NULL AND a.is_published = true
            """,
            article_id,
        )
        return dict(row) if row else None

    # --- Карточки участников платформы (блок profileRef) ---

    async def get_profile_briefs(
        self, specialist_ids: list[int], company_ids: list[int]
    ) -> dict[tuple[str, int], dict]:
        """
        Имя, роль и снимок специалистов и компаний — для блоков-упоминаний.

        Статья хранит только id участника, а имя, специализацию и аватар
        подставляет чтение: сменил человек фото в профиле — во всех статьях
        оно поменялось само.

        Условия видимости те же, что у публичного поиска (typesense/visibility):
        специалист активен, опубликован и верифицирован, компания опубликована
        и верифицирована. Кто под них не подходит, не возвращается вовсе —
        тогда упоминание отрисуется без ссылки на недоступную карточку.

        Ключ результата — пара (kind, id), как в самом блоке.
        """
        result: dict[tuple[str, int], dict] = {}

        if specialist_ids:
            rows = await self.pool.fetch(
                """
                SELECT s.id,
                       s.full_name AS name,
                       COALESCE(NULLIF(s.avatar_thumbnail, ''), s.avatar, '') AS photo,
                       COALESCE(
                           (
                               SELECT string_agg(sp.name, ', ' ORDER BY sp.name)
                               FROM mydb.specialist_specializations ss
                               JOIN mydb.specializations sp ON sp.id = ss.specialization_id
                               WHERE ss.specialist_id = s.id
                           ),
                           ''
                       ) AS note
                FROM mydb.specialists s
                WHERE s.id = ANY($1::int[])
                  AND s.deleted_at IS NULL
                  AND s.is_active = TRUE
                  AND COALESCE(s.is_published, TRUE) = TRUE
                  AND s.is_verified = TRUE
                """,
                specialist_ids,
            )
            for row in rows:
                result[("specialist", row["id"])] = dict(row)

        if company_ids:
            rows = await self.pool.fetch(
                """
                SELECT c.id,
                       c.name,
                       COALESCE(NULLIF(c.logo_thumbnail, ''), c.logo, '') AS photo,
                       COALESCE(c.description, '') AS note
                FROM mydb.companies c
                WHERE c.id = ANY($1::int[])
                  AND c.deleted_at IS NULL
                  AND c.is_published = TRUE
                  AND c.is_verified = TRUE
                """,
                company_ids,
            )
            for row in rows:
                result[("company", row["id"])] = dict(row)

        return result

    async def get_product_briefs(self, product_ids: list[int]) -> dict[int, dict]:
        """
        Название, магазин, цена и снимок товаров — для блоков-карточек товара.

        Видимость как в публичном поиске: товар опубликован, компания
        опубликована и верифицирована, категория верифицирована. Что под это
        не подходит, не возвращается — карточка такого товара в статье гаснет.
        """
        if not product_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT p.id,
                   p.name,
                   p.price,
                   COALESCE(comp.name, '') AS company_name,
                   COALESCE(pi.thumbnail_url, '') AS photo
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            JOIN mydb.categories c ON c.id = pg.category_id
            LEFT JOIN mydb.companies comp ON comp.id = pg.company_id
            LEFT JOIN LATERAL (
                SELECT COALESCE(pi2.thumbnail_url, pi2.image_url) AS thumbnail_url
                FROM mydb.product_images pi2
                WHERE pi2.product_id = p.id
                ORDER BY pi2.sort_order ASC NULLS LAST, pi2.id ASC
                LIMIT 1
            ) pi ON true
            WHERE p.id = ANY($1::int[])
              AND p.deleted_at IS NULL
              AND p.is_published = TRUE
              AND comp.is_published = TRUE
              AND comp.is_verified = TRUE
              AND c.is_verified = TRUE
            """,
            product_ids,
        )
        return {row["id"]: apply_company_discount(row) for row in rows}

    async def get_project_briefs(self, project_ids: list[int]) -> dict[int, dict]:
        """
        Название, тип, число товаров и обложка проектов — для блока-ссылки.

        Товары считаются те же, что покажет карточка проекта
        (`utils/project_product_sql`): строка связи переживает и
        мягкое удаление товара импортом, и снятие верификации с компании, и
        счёт по связям обещал бы в статье товары, которых на проекте не видно.

        Видимость как в публичном поиске: проект активен и опубликован, а его
        специалист верифицирован и опубликован; проекты площадки
        (created_by_admin) специалиста не требуют.
        """
        if not project_ids:
            return {}
        rows = await self.pool.fetch(
            f"""
            SELECT i.id,
                   i.name,
                   i.type,
                   COUNT(DISTINCT ip.product_id)
                       FILTER (WHERE {public_project_product_sql("pr")}) AS product_count,
                   COALESCE((
                       SELECT ii.thumbnail_url
                       FROM mydb.project_images ii
                       WHERE ii.project_id = i.id
                       ORDER BY ii.sort_order ASC, ii.id ASC
                       LIMIT 1
                   ), '') AS cover
            FROM mydb.projects i
            LEFT JOIN mydb.specialists s ON s.id = i.specialist_id AND s.deleted_at IS NULL
            LEFT JOIN mydb.project_products ip ON ip.project_id = i.id
            LEFT JOIN mydb.products pr ON pr.id = ip.product_id
            WHERE i.id = ANY($1::int[])
              AND i.deleted_at IS NULL
              AND i.is_active = TRUE
              AND i.is_published = TRUE
              AND (
                  i.created_by_admin = TRUE
                  OR (s.is_verified = TRUE AND COALESCE(s.is_published, TRUE) = TRUE)
              )
            GROUP BY i.id
            """,
            project_ids,
        )
        return {row["id"]: dict(row) for row in rows}

    # --- Запись ---

    async def create(self, specialist_id: int | None, data: dict) -> dict:
        """Создать статью. data: title, excerpt, content, is_published, reading_minutes."""
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.articles
                (specialist_id, author_name, created_by_admin, title, excerpt,
                 content, is_published, reading_minutes, published_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, CASE WHEN $7 THEN now() END)
            RETURNING id
            """,
            specialist_id,
            data.get("author_name"),
            data.get("created_by_admin", False),
            data["title"],
            data["excerpt"],
            data["content"],
            data["is_published"],
            data["reading_minutes"],
        )
        return await self.get_by_id(row["id"])

    async def update(self, article_id: int, fields: dict, mark_manual: bool = False) -> dict | None:
        """
        Частичное обновление. fields — уже провалидированные сервисом колонки
        (включая published_at, если менялся флаг публикации).
        """
        if not fields and not mark_manual:
            return await self.get_by_id(article_id)

        sets: list[str] = []
        params: list = []
        idx = 1
        for column, value in fields.items():
            sets.append(f"{column} = ${idx}")
            params.append(value)
            idx += 1
        if mark_manual:
            sets.append("manual_edited_at = now()")

        params.append(article_id)
        await self.pool.execute(
            f"""
            UPDATE mydb.articles
            SET {", ".join(sets)}
            WHERE id = ${idx} AND deleted_at IS NULL
            """,
            *params,
        )
        return await self.get_by_id(article_id)

    async def mark_manual_edit(self, article_id: int) -> None:
        """Отметить self-service правку статьи её владельцем-специалистом."""
        await self.pool.execute(
            """
            UPDATE mydb.articles
            SET manual_edited_at = now()
            WHERE id = $1 AND deleted_at IS NULL
            """,
            article_id,
        )

    async def soft_delete(self, article_id: int) -> bool:
        """Мягко удалить статью. False, если она уже удалена или не существует."""
        result = await self.pool.execute(
            """
            UPDATE mydb.articles
            SET deleted_at = now()
            WHERE id = $1 AND deleted_at IS NULL
            """,
            article_id,
        )
        return result.endswith("1")

    async def increment_views(self, article_id: int) -> None:
        """Инкремент счётчика просмотров опубликованной статьи."""
        await self.pool.execute(
            """
            UPDATE mydb.articles
            SET views_count = views_count + 1
            WHERE id = $1 AND deleted_at IS NULL AND is_published = true
            """,
            article_id,
        )

    # --- Фотографии ---

    async def add_image(self, article_id: int, image_url: str, thumbnail_url: str | None) -> dict:
        """Зарегистрировать загруженный в S3 файл за статьёй."""
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.article_images (article_id, image_url, thumbnail_url)
            VALUES ($1, $2, $3)
            RETURNING id, article_id, image_url, thumbnail_url
            """,
            article_id,
            image_url,
            thumbnail_url,
        )
        return dict(row)

    async def get_image(self, image_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, article_id, image_url, thumbnail_url
            FROM mydb.article_images
            WHERE id = $1
            """,
            image_id,
        )
        return dict(row) if row else None

    async def list_images(self, article_id: int) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, article_id, image_url, thumbnail_url
            FROM mydb.article_images
            WHERE article_id = $1
            ORDER BY id
            """,
            article_id,
        )
        return [dict(r) for r in rows]

    async def delete_image(self, image_id: int) -> bool:
        """Удалить строку фотографии. Обложка отвяжется по ON DELETE SET NULL."""
        result = await self.pool.execute(
            "DELETE FROM mydb.article_images WHERE id = $1",
            image_id,
        )
        return result.endswith("1")

    async def delete_images_of_article(self, article_id: int) -> int:
        """Удалить все строки фотографий статьи. Возвращает количество."""
        result = await self.pool.execute(
            "DELETE FROM mydb.article_images WHERE article_id = $1",
            article_id,
        )
        return int(result.rsplit(" ", 1)[-1] or 0)
