"""Статьи и ролики из `mydb` для админского отчёта по контенту.

Тот же приём, что в `repositories/company_analytics.py`: сервис аналитики о
владельцах не знает и знать не может, поэтому список id собирается здесь и
уезжает к нему явно. Разница ровно одна — здесь нет владельца вовсе.

**Почему отчёт глобальный, а не под компанией.** У статьи в `mydb.articles`
нет `company_id` совсем: автор это `specialist_id` либо админ
(`created_by_admin` + `author_name`). У ролика автор полиморфный
(`author_type` + `author_id`), и сегодня из десяти роликов девять админские.
Экран под компанией показывал бы пустоту почти всегда, поэтому вопрос
«как читают и досматривают наш контент» задаётся сразу по платформе.

Автор при этом остаётся подписью в строке, а не фильтром: он отвечает на
«чьё это», а не на «чей отчёт».
"""
from __future__ import annotations

import asyncpg

from app.utils.logging import get_logger

logger = get_logger("repositories.content_analytics")

# Что считается опубликованным. Для ролика формула повторяется буквально из
# `get_video_cards` в company_analytics и из `app/typesense/visibility.py`:
# «виден ли в ленте» обязан значить одно и то же во всех трёх местах, иначе
# отчёт однажды посчитает опубликованным то, чего в ленте нет.
#
# Имя без подчёркивания: формулу берёт и `repositories/specialist_analytics.py`.
# Колонки квалифицируются алиасом обязательно: `is_active` и `is_verified` есть
# не только у ролика, но и у компании со специалистом, а карточки собираются
# запросом с JOIN к обеим. Без алиаса PostgreSQL отвечает «column reference
# is ambiguous», и падает не отчёт компании, а весь список роликов.
def video_published(alias: str) -> str:
    return (
        f"({alias}.status = 'ready' AND {alias}.is_verified AND {alias}.is_active)"
    )


class ContentAnalyticsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    # ------------------------------------------------------------------ #
    # Статьи
    # ------------------------------------------------------------------ #

    async def get_article_ids(self, published_only: bool) -> list[int]:
        """id статей, о которых спрашиваем аналитику.

        Удалённые исключены всегда: у них не осталось ни заголовка, ни автора,
        и строка в отчёте была бы голым id. Снятые с публикации — остаются:
        тысяча прочтений не перестаёт быть фактом оттого, что статью убрали,
        и чаще всего именно это и хотят посмотреть.
        """
        rows = await self.pool.fetch(
            f"""
            SELECT id FROM mydb.articles
            WHERE deleted_at IS NULL
              {"AND is_published" if published_only else ""}
            ORDER BY id
            """
        )
        return [r["id"] for r in rows]

    async def get_article_cards(self, article_ids: list[int]) -> dict[int, dict]:
        """Карточки статей для строк списка: заголовок, обложка, автор, статус.

        Автор собирается здесь, а не на клиенте: он лежит в двух разных местах
        (специалист или подпись админа), и повторять этот выбор в TypeScript
        значило бы держать одно правило в двух языках.

        Обложка едет тем же запросом, что и заголовок: строка списка узнаётся по
        картинке раньше, чем по названию, и статья без неё стояла бы в одной
        таблице с работами и роликами голым текстом. Лежит она не в статье, а в
        `mydb.article_images` — тем же JOIN'ом, что и в `ArticleRepository`:
        колонки `cover_image` у статьи нет с миграции 139.
        """
        if not article_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT a.id,
                   a.title,
                   ci.image_url AS cover_url,
                   a.is_published,
                   a.published_at,
                   a.reading_minutes,
                   a.views_count,
                   a.specialist_id,
                   COALESCE(s.full_name, a.author_name) AS author_name
            FROM mydb.articles a
            LEFT JOIN mydb.specialists s ON s.id = a.specialist_id
            LEFT JOIN mydb.article_images ci ON ci.id = a.cover_image_id
            WHERE a.id = ANY($1::bigint[]) AND a.deleted_at IS NULL
            """,
            article_ids,
        )
        return {r["id"]: dict(r) for r in rows}

    async def get_article_card(self, article_id: int) -> dict | None:
        cards = await self.get_article_cards([article_id])
        return cards.get(article_id)

    # ------------------------------------------------------------------ #
    # Ролики
    # ------------------------------------------------------------------ #

    async def get_video_ids(self, published_only: bool) -> list[int]:
        rows = await self.pool.fetch(
            f"""
            SELECT id FROM mydb.video_posts
            WHERE deleted_at IS NULL
              {f"AND {video_published('video_posts')}" if published_only else ""}
            ORDER BY id
            """
        )
        return [r["id"] for r in rows]

    async def get_video_cards(self, video_ids: list[int]) -> dict[int, dict]:
        """Карточки роликов с подписью автора.

        `author_type` разбирается двумя LEFT JOIN с проверкой типа, а не одним
        по `author_id`: id компаний и специалистов идут из разных
        последовательностей и совпадают сплошь и рядом — без типа ролик
        компании подписался бы именем специалиста с тем же номером.
        """
        if not video_ids:
            return {}
        rows = await self.pool.fetch(
            f"""
            SELECT v.id,
                   v.title,
                   v.poster_url,
                   v.duration_seconds,
                   v.author_type,
                   v.author_id,
                   {video_published("v")} AS is_published,
                   v.status,
                   CASE v.author_type
                       WHEN 'company' THEN c.name
                       WHEN 'specialist' THEN s.full_name
                       ELSE NULL
                   END AS author_name
            FROM mydb.video_posts v
            LEFT JOIN mydb.companies c
                   ON v.author_type = 'company' AND c.id = v.author_id
            LEFT JOIN mydb.specialists s
                   ON v.author_type = 'specialist' AND s.id = v.author_id
            WHERE v.id = ANY($1::bigint[]) AND v.deleted_at IS NULL
            """,
            video_ids,
        )
        return {r["id"]: dict(r) for r in rows}

    async def get_video_card(self, video_id: int) -> dict | None:
        cards = await self.get_video_cards([video_id])
        return cards.get(video_id)
