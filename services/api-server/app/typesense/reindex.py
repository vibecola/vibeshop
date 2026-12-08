"""
Полная переиндексация PostgreSQL → Typesense.

Запуск:
    uv run python -m app.typesense.reindex                  # всё
    uv run python -m app.typesense.reindex --products       # только товары
    uv run python -m app.typesense.reindex --specialists    # только специалисты
    uv run python -m app.typesense.reindex --catalog        # только каталог
    uv run python -m app.typesense.reindex --projects       # только проекты
    uv run python -m app.typesense.reindex --companies      # только компании
    uv run python -m app.typesense.reindex --articles       # только статьи
    uv run python -m app.typesense.reindex --video-posts    # только видео-посты
"""

import argparse
import asyncio
from collections.abc import Callable

import asyncpg

from app.database import connect_db
from app.typesense.client import get_typesense_client
from app.typesense.indexer import (
    article_to_doc,
    category_to_doc,
    company_to_doc,
    product_to_doc,
    project_to_doc,
    room_to_doc,
    specialist_to_doc,
)

# Формула feed_rank живёт в sync.py в одном экземпляре: здесь выбираются все
# товары разом, поэтому подходит оконная форма. Смысл — см. комментарий там.
# Оттуда же приоритеты категорий по комнатам (room_priorities).
from app.typesense.sync import (
    _COMPANY_SERVICES_TEXT_SQL,
    _FEED_RANK_WINDOW_SQL,
    _PRODUCT_IMAGES_SQL,
    _PROJECT_FEED_SLOT_WINDOW_SQL,
    _PROJECT_IMAGES_SQL,
    _PROJECT_PRODUCT_COUNT_SQL,
    _ROOM_PRIORITIES_SQL,
    _SEARCH_ATTRIBUTES_SQL,
    _SPECIALIST_WORKS_SQL,
    _VIDEO_POST_AUTHOR_ALIVE_SQL,
    _VIDEO_POST_FIELDS_SQL,
    _VIDEO_POST_FROM_SQL,
    video_post_to_doc,
)
from app.utils.logging import get_logger

logger = get_logger("typesense.reindex")

_BATCH_SIZE = 100

# Полный срез товаров читается дольше command_timeout пула (30 с, app/database.py):
# 36 тыс. строк на проде 2026-09-30 — около полутора минут. С таймаутом пула
# переиндексация товаров из админки и из CLI обрывалась на чтении, оставляя
# только что пересозданную коллекцию пустой. Таймаут задаётся на сам запрос.
_FULL_PRODUCTS_READ_TIMEOUT_SECONDS = 900

# Ход работы: (сделано, всего). Нужен пульту в админке, который спрашивает
# статус фоновой переиндексации, пока она идёт. Командной строке он ни к чему,
# поэтому параметр необязательный и по умолчанию его нет: у CLI ход виден
# логом, и второй способ сказать то же самое ей не нужен.
ProgressFn = Callable[[int, int], None]


def _tick(on_progress: ProgressFn | None, done: int, total: int) -> None:
    """Сообщить ход, если его кто-то слушает."""
    if on_progress is not None:
        on_progress(done, total)

# ─── SQL ─────────────────────────────────────────────────────────────────────

_PRODUCTS_QUERY = f"""
    SELECT
        p.id, p.name, p.description, p.sku, p.price, p.old_price,
        p.is_published, p.is_custom, p.created_at, p.quantity, p.unit, p.brand,
        pg.category_id, pg.company_id, pg.source_category_norm,
        comp.name AS company_name,
        comp.priority_rank AS company_priority_rank,{_FEED_RANK_WINDOW_SQL}        c.name  AS category_name,
        pc.name AS parent_category_name,
        COALESCE((
            SELECT array_agg(DISTINCT anc.id)
            FROM (
                WITH RECURSIVE anc(id, parent_id) AS (
                    SELECT cc.id, cc.parent_id FROM mydb.categories cc WHERE cc.id = pg.category_id
                    UNION ALL
                    SELECT cp.id, cp.parent_id FROM mydb.categories cp JOIN anc ON cp.id = anc.parent_id
                )
                SELECT id FROM anc
            ) anc
        ), ARRAY[pg.category_id]::int[]) AS category_ancestor_ids,
        COALESCE((
            SELECT array_agg(anc.name)
            FROM (
                WITH RECURSIVE anc(id, parent_id, name) AS (
                    SELECT cc.id, cc.parent_id, cc.name
                    FROM mydb.categories cc WHERE cc.id = pg.category_id
                    UNION ALL
                    SELECT cp.id, cp.parent_id, cp.name
                    FROM mydb.categories cp JOIN anc ON cp.id = anc.parent_id
                )
                SELECT name FROM anc
            ) anc
        ), ARRAY[]::text[]) AS category_ancestor_names,
        pi.thumbnail_url AS image_url,
        comp.is_verified,
        comp.is_nationwide,
        comp.is_published AS comp_is_published,
        c.is_verified AS category_is_verified,
        COALESCE(
            array_agg(DISTINCT cc.city_id) FILTER (WHERE cc.city_id IS NOT NULL),
            ARRAY[]::int[]
        ) AS city_ids,
{_SEARCH_ATTRIBUTES_SQL}{_PRODUCT_IMAGES_SQL}{_ROOM_PRIORITIES_SQL}
    FROM mydb.products p
    JOIN mydb.productgroup pg ON p.group_id = pg.id
    LEFT JOIN mydb.categories c ON pg.category_id = c.id
    LEFT JOIN mydb.categories pc ON c.parent_id = pc.id
    LEFT JOIN LATERAL (
        SELECT COALESCE(pi2.thumbnail_url, pi2.image_url) AS thumbnail_url
        FROM mydb.product_images pi2
        WHERE pi2.product_id = p.id
        ORDER BY pi2.sort_order ASC NULLS LAST, pi2.id ASC
        LIMIT 1
    ) pi ON true
    LEFT JOIN mydb.companies comp ON pg.company_id = comp.id
    LEFT JOIN mydb.users u_comp ON comp.user_id = u_comp.id
    LEFT JOIN mydb.city_company cc ON cc.company_id = pg.company_id
    WHERE (comp.id IS NULL OR u_comp.deleted_at IS NULL)
      AND p.deleted_at IS NULL
    GROUP BY p.id, p.name, p.description, p.sku, p.price, p.old_price,
             p.is_published, p.is_custom, p.created_at, p.quantity, p.unit, p.brand, p.group_id,
             pg.category_id, pg.company_id, pg.source_category_norm, comp.name, comp.priority_rank,
             c.name, pc.name, pi.thumbnail_url,
             comp.is_verified, comp.is_nationwide, comp.is_published, c.is_verified
    ORDER BY p.id
"""

_SPECIALISTS_QUERY = f"""
    SELECT
        s.id, s.full_name, s.about, s.role, s.experience_years,
        s.avatar_thumbnail, s.is_active, s.is_published, s.is_verified, s.is_nationwide,
        s.priority_rank,
        s.availability_status, s.busy_until, s.availability_confirmed_at,
{_SPECIALIST_WORKS_SQL}
        comp.name AS company_name,
        (
            SELECT COUNT(*)
            FROM mydb.projects p
            WHERE p.specialist_id = s.id
              AND p.is_active = true
              AND p.is_published = true
              AND p.deleted_at IS NULL
              AND s.is_verified = true
              AND COALESCE(s.is_published, true) = true
        ) AS projects_count,
        COALESCE(
            array_agg(DISTINCT sp.name) FILTER (WHERE sp.name IS NOT NULL),
            ARRAY[]::text[]
        ) AS specializations,
        COALESCE(
            array_agg(DISTINCT seg.name) FILTER (WHERE seg.name IS NOT NULL),
            ARRAY[]::text[]
        ) AS segments,
        COALESCE(
            array_agg(DISTINCT cs.city_id) FILTER (WHERE cs.city_id IS NOT NULL),
            ARRAY[]::int[]
        ) AS city_ids
    FROM mydb.specialists s
    JOIN mydb.users u ON s.user_id = u.id
    LEFT JOIN mydb.companies comp ON s.company_id = comp.id
    LEFT JOIN mydb.specialist_specializations ss ON ss.specialist_id = s.id
    LEFT JOIN mydb.specializations sp ON sp.id = ss.specialization_id
    LEFT JOIN mydb.specialist_segments ssg ON ssg.specialist_id = s.id
    LEFT JOIN mydb.segments seg ON seg.id = ssg.segment_id
    LEFT JOIN mydb.city_specialist cs ON cs.specialist_id = s.id
    WHERE s.deleted_at IS NULL AND u.deleted_at IS NULL
    GROUP BY s.id, s.full_name, s.about, s.role, s.experience_years,
             s.avatar_thumbnail, s.is_active, s.is_published, s.is_verified, s.is_nationwide,
             s.priority_rank, s.availability_status, s.busy_until, s.availability_confirmed_at,
             comp.name
    ORDER BY s.id
"""

_CATEGORIES_QUERY = """
    SELECT id, name, parent_id, image_url, thumbnail_url, sort_order, is_verified, suggested_by_company_id
    FROM mydb.categories
    ORDER BY id
"""

_ROOMS_QUERY = """
    SELECT id, name, image_url, thumbnail_url, sort_order
    FROM mydb.rooms
    ORDER BY id
"""

_PROJECTS_QUERY = f"""
    SELECT
        i.id, i.name, i.description, i.type, i.is_active, i.is_published, i.is_idea,
        i.created_by_admin,
        i.created_at,
        {_PROJECT_FEED_SLOT_WINDOW_SQL}
        i.specialist_id,
        COALESCE(s.full_name, i.author_name) AS specialist_name,
        s.role AS specialist_role,
        s.company_id,
        s.is_verified AS specialist_is_verified,
        s.is_published AS specialist_is_published,
        {_PROJECT_PRODUCT_COUNT_SQL}
        jsonb_object_agg(iat.name, ia.value)
            FILTER (WHERE iat.name IS NOT NULL) AS attributes,
        (SELECT ii.thumbnail_url FROM mydb.project_images ii
         WHERE ii.project_id = i.id ORDER BY ii.sort_order ASC, ii.id ASC LIMIT 1) AS thumbnail_url,
{_PROJECT_IMAGES_SQL}    FROM mydb.projects i
    LEFT JOIN mydb.specialists s ON s.id = i.specialist_id AND s.deleted_at IS NULL
    LEFT JOIN mydb.users u ON s.user_id = u.id
    LEFT JOIN mydb.project_attributes ia ON ia.project_id = i.id
    LEFT JOIN mydb.project_attribute_types iat ON iat.id = ia.project_attribute_type_id
    WHERE i.deleted_at IS NULL AND (s.id IS NULL OR u.deleted_at IS NULL)
    GROUP BY i.id, s.full_name, s.role, s.company_id, s.is_verified, s.is_published
    ORDER BY i.id
"""

_ARTICLES_QUERY = """
    SELECT
        a.id, a.title, a.excerpt, a.is_published, a.published_at,
        a.views_count, a.reading_minutes, a.created_at,
        a.specialist_id, a.author_name, a.created_by_admin,
        ci.image_url AS cover_url,
        s.full_name AS specialist_name,
        s.company_id,
        s.is_verified AS specialist_is_verified,
        s.is_published AS specialist_is_published
    FROM mydb.articles a
    LEFT JOIN mydb.article_images ci ON ci.id = a.cover_image_id
    LEFT JOIN mydb.specialists s ON s.id = a.specialist_id AND s.deleted_at IS NULL
    LEFT JOIN mydb.users u ON s.user_id = u.id
    WHERE a.deleted_at IS NULL AND (s.id IS NULL OR u.deleted_at IS NULL)
    ORDER BY a.id
"""

# Подзапрос услуг — из sync.py (_COMPANY_SERVICES_TEXT_SQL): инкрементальный
# sync и полный реиндекс обязаны собирать services_text одинаково.
_COMPANIES_QUERY = f"""
    SELECT
        c.id, c.name, c.description, c.logo_thumbnail,
        c.is_published, c.is_verified, c.is_nationwide, c.priority_rank, c.created_at,
        COALESCE(
            array_agg(DISTINCT cc.city_id) FILTER (WHERE cc.city_id IS NOT NULL),
            ARRAY[]::int[]
        ) AS city_ids,
        {_COMPANY_SERVICES_TEXT_SQL}
    FROM mydb.companies c
    JOIN mydb.users u ON c.user_id = u.id
    LEFT JOIN mydb.city_company cc ON cc.company_id = c.id
    WHERE u.deleted_at IS NULL
    GROUP BY c.id
    ORDER BY c.id
"""

# Поля, джойны и условие живого автора — из sync.py (_VIDEO_POST_FIELDS_SQL /
# _VIDEO_POST_FROM_SQL / _VIDEO_POST_AUTHOR_ALIVE_SQL), чтобы инкрементальный
# sync и полный реиндекс не расходились ни в наборе колонок, ни в способе
# резолвить автора, ни в том, чьи ролики вообще попадают в индекс.
_VIDEO_POSTS_QUERY = f"""
    SELECT {_VIDEO_POST_FIELDS_SQL}
    {_VIDEO_POST_FROM_SQL}
    WHERE v.deleted_at IS NULL
{_VIDEO_POST_AUTHOR_ALIVE_SQL}    ORDER BY v.id
"""

async def _batch_import(
    collection_name: str,
    docs: list[dict],
    client,
) -> tuple[int, int]:
    """Батч-импорт документов в Typesense. Возвращает (ok, errors)."""
    if not docs:
        return 0, 0
    try:
        results = await asyncio.to_thread(
            client.collections[collection_name].documents.import_,
            docs,
            {"action": "upsert"},
        )
        errors = 0
        for idx, r in enumerate(results):
            if r.get("success") is False or "error" in r:
                errors += 1
                doc_id = docs[idx].get("id", f"index={idx}")
                logger.warning(f"[{collection_name}] Ошибка документа id={doc_id}: {r.get('error')}")
        return len(docs) - errors, errors
    except Exception as e:
        logger.error(f"[{collection_name}] Ошибка батча: {e}")
        return 0, len(docs)


async def reindex_products(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует все товары. Возвращает (ok, errors)."""
    rows = await pool.fetch(_PRODUCTS_QUERY, timeout=_FULL_PRODUCTS_READ_TIMEOUT_SECONDS)
    total = len(rows)
    logger.info(f"[products] Найдено: {total}")
    _tick(on_progress, 0, total)

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, total, _BATCH_SIZE):
        docs = [product_to_doc(dict(r)) for r in rows[i : i + _BATCH_SIZE]]
        batch_ok, batch_err = await _batch_import("products", docs, client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)
        logger.info(f"[products] Пакет {i // _BATCH_SIZE + 1}: {batch_ok} ок, {batch_err} ошибок")

    logger.info(f"[products] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


async def reindex_specialists(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует всех специалистов. Возвращает (ok, errors)."""
    rows = await pool.fetch(_SPECIALISTS_QUERY)
    total = len(rows)
    logger.info(f"[specialists] Найдено: {total}")
    _tick(on_progress, 0, total)

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, total, _BATCH_SIZE):
        docs = []
        for row in rows[i : i + _BATCH_SIZE]:
            r = dict(row)
            docs.append(specialist_to_doc(
                r,
                list(r.get("specializations") or []),
                list(r.get("segments") or []),
            ))
        batch_ok, batch_err = await _batch_import("specialists", docs, client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)
        logger.info(f"[specialists] Пакет {i // _BATCH_SIZE + 1}: {batch_ok} ок, {batch_err} ошибок")

    logger.info(f"[specialists] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


async def reindex_catalog(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует категории и комнаты. Возвращает (ok, errors)."""
    cat_rows  = await pool.fetch(_CATEGORIES_QUERY)
    room_rows = await pool.fetch(_ROOMS_QUERY)
    total = len(cat_rows) + len(room_rows)
    logger.info(f"[catalog] Найдено: {len(cat_rows)} категорий, {len(room_rows)} комнат")
    _tick(on_progress, 0, total)

    docs = [category_to_doc(dict(r)) for r in cat_rows]
    docs += [room_to_doc(dict(r)) for r in room_rows]

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, len(docs), _BATCH_SIZE):
        batch_ok, batch_err = await _batch_import("catalog", docs[i : i + _BATCH_SIZE], client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)

    logger.info(f"[catalog] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


async def reindex_projects(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует все проекты. Возвращает (ok, errors)."""
    rows = await pool.fetch(_PROJECTS_QUERY)
    total = len(rows)
    logger.info(f"[projects] Найдено: {total}")
    _tick(on_progress, 0, total)

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, total, _BATCH_SIZE):
        docs = [project_to_doc(dict(r)) for r in rows[i : i + _BATCH_SIZE]]
        batch_ok, batch_err = await _batch_import("projects", docs, client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)
        logger.info(f"[projects] Пакет {i // _BATCH_SIZE + 1}: {batch_ok} ок, {batch_err} ошибок")

    logger.info(f"[projects] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


async def reindex_companies(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует все компании. Возвращает (ok, errors)."""
    rows = await pool.fetch(_COMPANIES_QUERY)
    total = len(rows)
    logger.info(f"[companies] Найдено: {total}")
    _tick(on_progress, 0, total)

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, total, _BATCH_SIZE):
        docs = [company_to_doc(dict(r)) for r in rows[i : i + _BATCH_SIZE]]
        batch_ok, batch_err = await _batch_import("companies", docs, client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)
        logger.info(f"[companies] Пакет {i // _BATCH_SIZE + 1}: {batch_ok} ок, {batch_err} ошибок")

    logger.info(f"[companies] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


async def reindex_video_posts(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует все видео-посты. Возвращает (ok, errors)."""
    rows = await pool.fetch(_VIDEO_POSTS_QUERY)
    total = len(rows)
    logger.info(f"[video_posts] Найдено: {total}")
    _tick(on_progress, 0, total)

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, total, _BATCH_SIZE):
        docs = [video_post_to_doc(dict(r)) for r in rows[i : i + _BATCH_SIZE]]
        batch_ok, batch_err = await _batch_import("video_posts", docs, client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)
        logger.info(f"[video_posts] Пакет {i // _BATCH_SIZE + 1}: {batch_ok} ок, {batch_err} ошибок")

    logger.info(f"[video_posts] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


async def reindex_articles(
    pool: asyncpg.Pool,
    on_progress: ProgressFn | None = None,
) -> tuple[int, int]:
    """Переиндексирует все статьи. Возвращает (ok, errors)."""
    rows = await pool.fetch(_ARTICLES_QUERY)
    total = len(rows)
    logger.info(f"[articles] Найдено: {total}")
    _tick(on_progress, 0, total)

    client = get_typesense_client()
    ok = errors = 0
    for i in range(0, total, _BATCH_SIZE):
        docs = [article_to_doc(dict(r)) for r in rows[i : i + _BATCH_SIZE]]
        batch_ok, batch_err = await _batch_import("articles", docs, client)
        ok += batch_ok
        errors += batch_err
        _tick(on_progress, min(i + _BATCH_SIZE, total), total)
        logger.info(f"[articles] Пакет {i // _BATCH_SIZE + 1}: {batch_ok} ок, {batch_err} ошибок")

    logger.info(f"[articles] Итог: {ok}/{total} успешно, {errors} ошибок")
    return ok, errors


# ─── Entrypoint ───────────────────────────────────────────────────────────────

async def _main(
    run_products: bool,
    run_specialists: bool,
    run_catalog: bool,
    run_projects: bool,
    run_companies: bool,
    run_articles: bool,
    run_video_posts: bool,
) -> None:
    pool = await connect_db()
    try:
        total_ok = total_errors = 0

        if run_products:
            ok, err = await reindex_products(pool)
            total_ok += ok
            total_errors += err

        if run_specialists:
            ok, err = await reindex_specialists(pool)
            total_ok += ok
            total_errors += err

        if run_catalog:
            ok, err = await reindex_catalog(pool)
            total_ok += ok
            total_errors += err

        if run_projects:
            ok, err = await reindex_projects(pool)
            total_ok += ok
            total_errors += err

        if run_companies:
            ok, err = await reindex_companies(pool)
            total_ok += ok
            total_errors += err

        if run_articles:
            ok, err = await reindex_articles(pool)
            total_ok += ok
            total_errors += err

        if run_video_posts:
            ok, err = await reindex_video_posts(pool)
            total_ok += ok
            total_errors += err

        logger.info(f"=== Общий итог: {total_ok} ок, {total_errors} ошибок ===")
    finally:
        await pool.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Переиндексация данных в Typesense")
    parser.add_argument("--products",    action="store_true", help="Индексировать товары")
    parser.add_argument("--specialists", action="store_true", help="Индексировать специалистов")
    parser.add_argument("--catalog",     action="store_true", help="Индексировать каталог (категории + комнаты)")
    parser.add_argument("--projects",    action="store_true", help="Индексировать проекты")
    parser.add_argument("--companies",   action="store_true", help="Индексировать компании")
    parser.add_argument("--articles",    action="store_true", help="Индексировать статьи")
    parser.add_argument("--video-posts", action="store_true", help="Индексировать видео-посты")
    args = parser.parse_args()

    # Без флагов — переиндексировать всё
    run_all = not (
        args.products
        or args.specialists
        or args.catalog
        or args.projects
        or args.companies
        or args.articles
        or args.video_posts
    )

    asyncio.run(_main(
        run_products    = run_all or args.products,
        run_specialists = run_all or args.specialists,
        run_catalog     = run_all or args.catalog,
        run_projects    = run_all or args.projects,
        run_companies   = run_all or args.companies,
        run_articles    = run_all or args.articles,
        run_video_posts = run_all or args.video_posts,
    ))
