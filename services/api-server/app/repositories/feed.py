"""SQL ленты: кандидаты с признаками, карточки по списку id, признаки объектов.

Предикат публичности проекта здесь повторяет typesense/visibility.project_is_public
и _project_is_public_sql в typesense/sync.py: админский проект публичен без
специалиста, обычный требует верифицированного и опубликованного. Текст
продублирован, а не импортирован из sync.py: репозиторий не должен зависеть
от модуля синхронизации индекса.

Карточки собираются одним запросом на страницу: галерея и атрибуты через
jsonb_agg (кодек jsonb зарегистрирован в database.init_db, asyncpg отдаёт
готовые списки), порядок — по переданному списку id, восстанавливается в Python.
"""
from __future__ import annotations

import asyncpg

from app.models.feed import ProjectFacts
from app.utils.project_product_sql import public_project_product_sql

_PUBLIC_SQL = """
    i.is_active AND i.is_published
    AND (
        i.created_by_admin
        OR (COALESCE(s.is_verified, false) AND COALESCE(s.is_published, true))
    )
"""

_CANDIDATES_SQL = f"""
    SELECT
        i.id,
        i.created_at,
        i.specialist_id,
        i.created_by_admin,
        s.priority_rank,
        COALESCE(fs.quality_score, 0)::float8 AS quality_score,
        COALESCE(fs.impressions_30d, 0)       AS impressions_30d,
        COALESCE(fs.views_30d, 0)             AS views_30d
    FROM mydb.projects i
    LEFT JOIN mydb.specialists s ON s.id = i.specialist_id AND s.deleted_at IS NULL
    LEFT JOIN mydb.users u ON u.id = s.user_id
    LEFT JOIN mydb.feed_object_stats fs
           ON fs.entity_type = 'project' AND fs.entity_id = i.id
    WHERE i.deleted_at IS NULL
      AND (s.id IS NULL OR u.deleted_at IS NULL)
      AND ($1::text IS NULL OR i.type = $1)
      AND i.is_idea = $2
      AND s.role IS DISTINCT FROM 'master'
      AND {_PUBLIC_SQL}
"""

_CARDS_SQL = f"""
    SELECT
        i.id, i.name, i.description, i.type, i.is_idea, i.created_by_admin, i.author_name,
        i.specialist_id,
        CASE WHEN s.is_published THEN s.full_name END AS specialist_name,
        CASE WHEN s.is_published
             THEN COALESCE(NULLIF(s.avatar_thumbnail, ''), s.avatar)
        END AS specialist_avatar,
        COALESCE(s.is_verified, false) AS specialist_is_verified,
        COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                       'url', pj.image_url,
                       'thumbnail_url', COALESCE(NULLIF(pj.thumbnail_url, ''), pj.image_url))
                   ORDER BY pj.sort_order ASC, pj.id ASC)
            FROM mydb.project_images pj WHERE pj.project_id = i.id
        ), '[]'::jsonb) AS images,
        COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                       'type_id', iat.id, 'type_name', iat.name, 'value', ia.value)
                   ORDER BY iat.sort_order ASC, iat.id ASC)
            FROM mydb.project_attributes ia
            JOIN mydb.project_attribute_types iat ON iat.id = ia.project_attribute_type_id
            WHERE ia.project_id = i.id
        ), '[]'::jsonb) AS attributes,
        (SELECT count(*)
           FROM mydb.project_products pp
           JOIN mydb.products pr ON pr.id = pp.product_id
          WHERE pp.project_id = i.id
            AND {public_project_product_sql("pr")})::int AS product_count
    FROM mydb.projects i
    LEFT JOIN mydb.specialists s ON s.id = i.specialist_id AND s.deleted_at IS NULL
    LEFT JOIN mydb.users u ON u.id = s.user_id
    WHERE i.id = ANY($1::int[])
      AND i.deleted_at IS NULL
      AND (s.id IS NULL OR u.deleted_at IS NULL)
      AND {_PUBLIC_SQL}
"""

_FACTS_SELECT = """
    SELECT
        i.id,
        length(COALESCE(i.description, ''))::int AS description_len,
        (SELECT count(*) FROM mydb.project_images x WHERE x.project_id = i.id)::int AS image_count,
        (SELECT count(*) FROM mydb.project_attributes x WHERE x.project_id = i.id)::int AS attribute_count,
        (SELECT count(*) FROM mydb.project_technologies x WHERE x.project_id = i.id)::int AS technology_count,
        (SELECT count(*) FROM mydb.project_plans x WHERE x.project_id = i.id)::int AS plan_count,
        (SELECT count(*)
           FROM mydb.project_products pp
           JOIN mydb.products pr ON pr.id = pp.product_id AND pr.deleted_at IS NULL
          WHERE pp.project_id = i.id)::int AS product_count
    FROM mydb.projects i
    WHERE i.deleted_at IS NULL
"""

_UPSERT_QUALITY_SQL = """
    INSERT INTO mydb.feed_object_stats
        (entity_type, entity_id, quality_score, quality_breakdown, quality_version, quality_updated_at)
    VALUES ($1, $2, $3, $4::jsonb, $5, now())
    ON CONFLICT (entity_type, entity_id) DO UPDATE SET
        quality_score      = EXCLUDED.quality_score,
        quality_breakdown  = EXCLUDED.quality_breakdown,
        quality_version    = EXCLUDED.quality_version,
        quality_updated_at = now()
"""

_UPSERT_STATS_SQL = """
    INSERT INTO mydb.feed_object_stats
        (entity_type, entity_id, impressions_30d, views_30d, cart_30d, stats_updated_at)
    VALUES ($1, $2, $3, $4, $5, now())
    ON CONFLICT (entity_type, entity_id) DO UPDATE SET
        impressions_30d  = EXCLUDED.impressions_30d,
        views_30d        = EXCLUDED.views_30d,
        cart_30d         = EXCLUDED.cart_30d,
        stats_updated_at = now()
"""


def _facts(row) -> ProjectFacts:
    return ProjectFacts(
        description_len=int(row["description_len"]),
        image_count=int(row["image_count"]),
        attribute_count=int(row["attribute_count"]),
        technology_count=int(row["technology_count"]),
        plan_count=int(row["plan_count"]),
        product_count=int(row["product_count"]),
    )


class FeedRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_project_candidates(self, *, project_type: str | None, is_idea: bool) -> list[dict]:
        rows = await self.pool.fetch(_CANDIDATES_SQL, project_type, is_idea)
        return [dict(r) for r in rows]

    async def get_project_cards(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        rows = await self.pool.fetch(_CARDS_SQL, ids)
        by_id = {int(r["id"]): dict(r) for r in rows}
        return [by_id[i] for i in ids if i in by_id]

    async def get_project_facts(self, project_id: int) -> ProjectFacts | None:
        row = await self.pool.fetchrow(_FACTS_SELECT + " AND i.id = $1", project_id)
        return _facts(row) if row else None

    async def list_all_project_facts(self) -> list[tuple[int, ProjectFacts]]:
        rows = await self.pool.fetch(_FACTS_SELECT)
        return [(int(r["id"]), _facts(r)) for r in rows]

    async def list_public_project_ids(self) -> list[int]:
        rows = await self.pool.fetch(
            f"""
            SELECT i.id
            FROM mydb.projects i
            LEFT JOIN mydb.specialists s ON s.id = i.specialist_id AND s.deleted_at IS NULL
            LEFT JOIN mydb.users u ON u.id = s.user_id
            WHERE i.deleted_at IS NULL
              AND (s.id IS NULL OR u.deleted_at IS NULL)
              AND {_PUBLIC_SQL}
            """
        )
        return [int(r["id"]) for r in rows]

    async def upsert_quality(
        self, entity_type: str, entity_id: int, score: float, breakdown: dict, version: int
    ) -> None:
        await self.pool.execute(_UPSERT_QUALITY_SQL, entity_type, entity_id, score, breakdown, version)

    async def upsert_stats_many(self, entity_type: str, rows: list[tuple[int, int, int, int]]) -> None:
        """rows: (entity_id, показы, открытия, корзина). Корзина у проектов всегда 0 —
        это честный ноль (корзины у проекта нет), а не отсутствие данных."""
        if not rows:
            return
        await self.pool.executemany(
            _UPSERT_STATS_SQL,
            [(entity_type, entity_id, impressions, views, cart)
             for entity_id, impressions, views, cart in rows],
        )
