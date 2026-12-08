"""Репозиторий фото-поиска: ближайшие товары по эмбеддингу через pgvector.

Дедуп по товару: DISTINCT ON (product_id) берёт лучший (ближайший) кадр каждого
товара, затем топ-k товаров по дистанции. Возвращает product_id + distance + сам
ближайший кадр (image_url/thumbnail_url) — тот, чья это дистанция. Так фронт
показывает именно совпавшее фото и не шлёт доп. запрос за картинкой. Vector(384)
(~1.5 КБ) в выдачу НЕ кладём; прочие детали товара клиент тянет через detail/Typesense
(см. правило про отсутствие list-эндпоинтов).

Фильтр видимости повторяет каноничный is_public для товаров (typesense/visibility.py):
товар опубликован (не черновик), компания опубликована И верифицирована, категория
верифицирована. Иначе фото-поиск светил бы черновики и товары неверифицированных
компаний. category берём через productgroup (pg.category_id), company — по денормали-
зованному products.company_id (триггер products_set_company_id, миграция 033).

HNSW-индекс пока не нужен: на ~36k точный фильтрованный косинус sub-ms.
Вектор запроса передаём текстовым литералом '[...]' с кастом $1::vector.
"""
from __future__ import annotations

import asyncpg

FIND_SIMILAR_SQL = """
    SELECT product_id, distance, image_url, thumbnail_url FROM (
        SELECT DISTINCT ON (pi.product_id)
               pi.product_id AS product_id,
               pi.image_embedding <=> $1::vector AS distance,
               pi.image_url     AS image_url,
               pi.thumbnail_url AS thumbnail_url
          FROM mydb.product_images pi
          JOIN mydb.products p       ON p.id = pi.product_id
          JOIN mydb.productgroup pg  ON pg.id = p.group_id
          JOIN mydb.companies comp   ON comp.id = p.company_id
          JOIN mydb.categories cat   ON cat.id = pg.category_id
         CROSS JOIN mydb.visual_search_settings vss
         WHERE pi.image_embedding IS NOT NULL
           AND (pi.image_embedding <=> $1::vector)
               <= 1.0 - (vss.similarity_threshold_percent::double precision / 100.0)
           AND ($2::int IS NULL OR p.company_id = $2)  -- NULL = по всему каталогу
           AND p.deleted_at IS NULL
           AND p.is_published            -- товар опубликован (не черновик)
           AND comp.is_published         -- профиль компании открыт
           AND comp.is_verified          -- компания верифицирована
           AND cat.is_verified           -- категория верифицирована
         ORDER BY pi.product_id, distance
    ) t
    ORDER BY distance
    LIMIT $3
"""


GET_SIMILARITY_THRESHOLD_SQL = """
    SELECT similarity_threshold_percent, updated_by, updated_at
    FROM mydb.visual_search_settings
    WHERE singleton = TRUE
"""

UPSERT_SIMILARITY_THRESHOLD_SQL = """
    INSERT INTO mydb.visual_search_settings (
        singleton, similarity_threshold_percent, updated_by, updated_at
    )
    VALUES (TRUE, $1, $2, NOW())
    ON CONFLICT (singleton) DO UPDATE
        SET similarity_threshold_percent = EXCLUDED.similarity_threshold_percent,
            updated_by = EXCLUDED.updated_by,
            updated_at = NOW()
    RETURNING similarity_threshold_percent, updated_by, updated_at
"""


def _vec_literal(vec: list[float]) -> str:
    """list[float] -> текстовый литерал pgvector '[v0,v1,...]' (кастуется $1::vector)."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


class VisualSearchRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def find_similar(
        self, query_vec: list[float], company_id: int | None, k: int
    ) -> list[dict]:
        """Топ-k уникальных товаров, ближайших к вектору запроса.

        company_id=None — поиск по всему каталогу (все компании); иначе скоуп на одну.
        """
        rows = await self.pool.fetch(
            FIND_SIMILAR_SQL, _vec_literal(query_vec), company_id, k
        )
        return [
            {
                "product_id": r["product_id"],
                "distance": r["distance"],
                "image_url": r["image_url"],
                "thumbnail_url": r["thumbnail_url"],
            }
            for r in rows
        ]

    async def get_similarity_threshold(self) -> dict:
        """Return the persisted visual search threshold and audit fields."""
        row = await self.pool.fetchrow(GET_SIMILARITY_THRESHOLD_SQL)
        return dict(row)

    async def update_similarity_threshold(
        self, *, similarity_threshold_percent: float, updated_by: int | None
    ) -> dict:
        row = await self.pool.fetchrow(
            UPSERT_SIMILARITY_THRESHOLD_SQL,
            similarity_threshold_percent,
            updated_by,
        )
        return dict(row)
