"""
Инкрементальная синхронизация PostgreSQL → Typesense.

Фоновые задачи удерживаются до завершения. Синхронизация одного специалиста
сериализуется PostgreSQL advisory lock, чтобы старый upsert не перезаписал новый.
"""
import asyncio
import json
from collections.abc import Coroutine
from typing import Any

import asyncpg
from typesense.exceptions import ObjectNotFound

from app.config import settings
from app.typesense.client import get_typesense_bulk_client, get_typesense_client
from app.typesense.indexer import (
    article_to_doc,
    build_room_fields,
    company_to_doc,
    product_to_doc,
    project_to_doc,
    specialist_to_doc,
)
from app.typesense.visibility import project_is_public, video_post_is_public
from app.utils.logging import get_logger
from app.utils.project_product_sql import public_project_product_sql
from app.utils.short_code import build_share_url, encode_id

logger = get_logger("typesense.sync")

_background_tasks: set[asyncio.Task[Any]] = set()


def _background_task_done(task: asyncio.Task[Any]) -> None:
    _background_tasks.discard(task)
    if task.cancelled():
        return
    exception = task.exception()
    if exception is not None:
        logger.error(
            "Typesense: необработанная ошибка фоновой задачи %s: %s",
            task.get_name(),
            exception,
            exc_info=(type(exception), exception, exception.__traceback__),
        )


def schedule(
    coroutine: Coroutine[Any, Any, Any],
    *,
    name: str | None = None,
) -> asyncio.Task[Any]:
    """Запустить фоновую задачу и удерживать сильную ссылку до её завершения."""
    task = asyncio.create_task(coroutine, name=name)
    _background_tasks.add(task)
    task.add_done_callback(_background_task_done)
    return task


async def drain_background_tasks(timeout: float = 10.0) -> None:
    """Дождаться фоновых Typesense-задач перед штатным закрытием пула БД."""
    tasks = list(_background_tasks)
    if not tasks:
        return

    done, pending = await asyncio.wait(tasks, timeout=timeout)
    if pending:
        logger.warning(
            "Typesense: %s фоновых задач не завершились за %.1f с, отменяем",
            len(pending),
            timeout,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    if done:
        await asyncio.gather(*done, return_exceptions=True)


# ─── Products ────────────────────────────────────────────────────────────────

# Приоритет компаний, у которых он не задан. Такие товары не выкидываются из
# ленты, а получают самый большой штраф — попадаются реже приоритетных, но
# попадаются.
_FEED_RANK_DEFAULT_PRIORITY = 30

# feed_rank = позиция товара внутри его компании (1 = самый свежий) × штраф за
# приоритет компании. Сортировка feed_rank:asc чередует компании между собой
# («мозаика»), но приоритетные всплывают чаще: первый товар компании с рангом 1
# получает 1.1, первый товар компании без приоритета — 4.0, второй товар
# приоритетной — 2.2. Ни одна компания не исчезает из выдачи целиком, в отличие
# от жёсткой сортировки по company_priority_rank.
#
# ВАЖНО: ранг глобальный по компании, а не по категории. В нефильтрованной ленте
# («Рекомендуем», q=*) мозаика работает как задумано; внутри узкой категории
# компания, для которой эта категория — старый ассортимент, уедет в хвост целиком,
# потому что у всех её товаров здесь большие ранги. Считать ранг для каждой
# категории отдельно — это N полей вместо одного, сознательно не делаем.
#
# Позиции слегка «плывут» между полными переиндексациями: новый товар компании
# получает корректный ранг, но у более старых он не пересчитывается, и значения
# начинают повторяться. Дубли рангов безвредны — порядок внутри них просто
# становится произвольным, а полный reindex всё выравнивает. Пересчитывать всю
# компанию на каждую вставку было бы O(товаров компании) на импорт.
#
# Множитель вынесен отдельно: две формы ниже обязаны считать его одинаково.
_FEED_RANK_PENALTY_SQL = f"(1 + COALESCE(comp.priority_rank, {_FEED_RANK_DEFAULT_PRIORITY}) / 10.0)"

# Форма 1 — оконная функция. Применима только там, где выбираются ВСЕ товары
# компании разом (полный реиндекс, ресинк компании): окно считает позицию внутри
# выборки, и на неполной выборке дало бы неверный ранг.
_FEED_RANK_WINDOW_SQL = f"""
        ROW_NUMBER() OVER (
            PARTITION BY pg.company_id
            ORDER BY p.created_at DESC, p.id DESC
        ) * {_FEED_RANK_PENALTY_SQL} AS feed_rank,
"""

# Форма 2 — коррелированный подзапрос. Для выборок, ограниченных одним товаром /
# категорией / поддеревом: позиция нужна в рамках всех товаров компании, а не
# выбранного подмножества. Дороже оконной, поэтому там, где подходит форма 1,
# используется она.
#
# IS NOT DISTINCT FROM, а не «=»: у товаров без компании company_id равен NULL, и
# обычное сравнение дало бы NULL → COUNT(*) = 0 → ранг 1 у каждого такого товара.
# PARTITION BY в форме 1 складывает все NULL в одну группу, и эта форма обязана
# вести себя так же — иначе порядок ленты зависел бы от того, каким путём товар
# попал в индекс.
_FEED_RANK_SQL = f"""
        (
            SELECT COUNT(*) + 1
            FROM mydb.products p2
            JOIN mydb.productgroup pg2 ON p2.group_id = pg2.id
            WHERE pg2.company_id IS NOT DISTINCT FROM pg.company_id
              AND p2.deleted_at IS NULL
              AND (p2.created_at, p2.id) > (p.created_at, p.id)
        ) * {_FEED_RANK_PENALTY_SQL} AS feed_rank,
"""

# Комнаты товара + приоритет его категории в каждой из них (NEC-486):
# {room_id: min(room_categories.sort_order)}. Заменяет прежний array_agg(room_id) —
# room_ids собирается в indexer из ключей, чтобы не гонять рекурсивный обход
# категорий дважды на каждый товар.
#
# MIN: категория товара может входить в комнату сразу несколькими предками
# (сама категория + её родитель привязаны к одной комнате) — берётся сильнейший
# приоритет, иначе привязка родителя «разжаловала» бы точечно поднятую категорию.
#
# Значение по умолчанию '{}' (товар вне комнат) — не NULL: indexer одинаково
# обрабатывает «нет ключей» и «пустой объект», а COALESCE убирает ветку None.
_ROOM_PRIORITIES_SQL = """
        COALESCE((
            SELECT jsonb_object_agg(rp.room_id, rp.sort_order)
            FROM (
                SELECT rc.room_id, MIN(rc.sort_order) AS sort_order
                FROM mydb.room_categories rc
                WHERE rc.category_id IN (
                    WITH RECURSIVE anc(id, parent_id) AS (
                        SELECT cc.id, cc.parent_id FROM mydb.categories cc WHERE cc.id = pg.category_id
                        UNION ALL
                        SELECT cp.id, cp.parent_id FROM mydb.categories cp JOIN anc ON cp.id = anc.parent_id
                    )
                    SELECT id FROM anc
                )
                GROUP BY rc.room_id
            ) rp
        ), '{}'::jsonb) AS room_priorities
"""

# Все изображения товара в порядке карточки (sort_order, затем id) — тот же
# порядок, каким первую картинку выбирает LATERAL ниже, поэтому нулевой элемент
# массивов равен главной картинке. Главная остаётся отдельным полем
# (image_thumbnail): витрина, которой нужна одна обложка, не разбирает массив.
# Массивов два: image_urls — оригиналы (открыть во весь экран),
# image_thumbnails — превью для галереи. Длина и порядок у них совпадают, i-е
# превью относится к i-му оригиналу: image_url в product_images NOT NULL, а
# пустой thumbnail_url (старые изображения) заменяется оригиналом.
_PRODUCT_IMAGES_SQL = """
        COALESCE((
            SELECT array_agg(pim.image_url ORDER BY pim.sort_order ASC NULLS LAST, pim.id ASC)
            FROM mydb.product_images pim
            WHERE pim.product_id = p.id
        ), ARRAY[]::text[]) AS image_urls,
        COALESCE((
            SELECT array_agg(COALESCE(NULLIF(pim.thumbnail_url, ''), pim.image_url)
                             ORDER BY pim.sort_order ASC NULLS LAST, pim.id ASC)
            FROM mydb.product_images pim
            WHERE pim.product_id = p.id
        ), ARRAY[]::text[]) AS image_thumbnails,
"""

# Характеристики товара: имя → {"v": все значения в порядке карточки,
# "n": числа (numeric_value) для числовых характеристик}. Из «v» строятся и
# старые attr_* (первое значение строкой — их так читают выпущенные сборки
# приложения), и поля фильтров f_* (массив строк); из «n» — fn_* для фильтра
# «от–до» (NEC-452). Раньше здесь был jsonb_object_agg(имя, значение): у
# товара с двумя цоколями в индекс попадал один, а число лежало текстом.
_SEARCH_ATTRIBUTES_SQL = """
        (SELECT jsonb_object_agg(sa.name, sa.vals)
         FROM (
             SELECT a.name,
                    jsonb_build_object(
                        'v', jsonb_agg(av.display_value ORDER BY pa.sort_order NULLS LAST, av.id),
                        'n', jsonb_agg(av.numeric_value ORDER BY pa.sort_order NULLS LAST, av.id)
                             FILTER (WHERE a.value_type = 'number' AND av.numeric_value IS NOT NULL)
                    ) AS vals
             FROM mydb.product_attributes pa
             JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
             JOIN mydb.attributes a ON a.id = av.attribute_id
             WHERE pa.product_id = p.id
             GROUP BY a.name
         ) sa) AS search_attributes,
""" + """
        (SELECT jsonb_object_agg(sh.name, sh.vals)
         FROM (
             SELECT a.name,
                    jsonb_build_object(
                        'v', jsonb_agg(DISTINCT h.value_text),
                        'n', jsonb_agg(DISTINCT mydb.attr_numeric(h.value_text))
                             FILTER (WHERE a.value_type = 'number' AND mydb.attr_numeric(h.value_text) IS NOT NULL)
                    ) AS vals
             FROM mydb.product_search_hints h
             JOIN mydb.attributes a ON a.id = h.attribute_id
             WHERE h.product_id = p.id
               AND NOT EXISTS (
                   SELECT 1
                   FROM mydb.product_attributes pa_h
                   JOIN mydb.attribute_values av_h ON av_h.id = pa_h.attribute_value_id
                   WHERE pa_h.product_id = p.id AND av_h.attribute_id = h.attribute_id
               )
             GROUP BY a.name
         ) sh) AS search_hints,
""" + """
        (SELECT jsonb_object_agg(fv.name, fv.vals)
         FROM (
             SELECT a.name,
                    jsonb_build_object(
                        'v', jsonb_agg(f.value_text ORDER BY f.value_num NULLS LAST, f.value_text),
                        'n', jsonb_agg(f.value_num ORDER BY f.value_num) FILTER (WHERE f.value_num IS NOT NULL)
                    ) AS vals
             FROM mydb.product_filter_values f
             JOIN mydb.attributes a ON a.id = f.attribute_id
             WHERE f.product_id = p.id
             GROUP BY a.name
         ) fv) AS filter_values,
        coalesce((SELECT s.enabled FROM mydb.filter_layer_settings s WHERE s.id), false) AS filter_layer_on,
        ARRAY(
            SELECT a.name
            FROM mydb.category_filter_layer_overrides o
            JOIN mydb.attributes a ON a.id = o.attribute_id
            WHERE o.category_id = pg.category_id
        ) AS filter_layer_overrides,
"""
# filter_values (NEC-634) — слой фильтров: значения НАШИХ характеристик,
# разобранные из пар поставщика по словарям (app/services/filter_layer). Когда
# filter_layer_on, поля f_*/fn_* строятся только из него, а search_attributes
# идёт лишь в attr_* — карточку выпущенных сборок.
# filter_layer_overrides (NEC-671) — только заданные характеристики категории
# берутся из слоя, пока общий переключатель выключен.
# search_hints (NEC-627) — значения, которые вывели мы, а не производитель
# (mydb.product_search_hints): только для характеристик, которых у товара от
# производителя нет. Та же форма, что у search_attributes, но в документ они
# идут только в f_*/fn_* (indexer.product_to_doc) — не в attr_*, которые
# выпущенные сборки показывают на карточке. Стоит в той же константе, чтобы
# пять запросов индексации и полный реиндекс не разошлись.

# Все запросы товаров джойнят владельца компании и отбрасывают товар, если его
# аккаунт удалён (`u_comp.deleted_at`). Удаление аккаунта снимает документы из
# Typesense сразу (services/users.delete_me), но без этого условия их возвращал
# бы любой следующий ресинк — верификация категории, импорт, пересчёт
# приоритета, — потому что сами товары остаются опубликованными, а компания —
# верифицированной. Условие повторяет reindex._PRODUCTS_QUERY, где оно было с
# самого начала: два пути индексации обязаны видеть один и тот же каталог.
# `comp.id IS NULL` — группа без компании (такого на проде нет, но джойн
# внешний, и NULL не должен молча выкидывать товар из индекса).
_PRODUCT_QUERY = f"""
    SELECT
        p.id, p.name, p.description, p.sku, p.price, p.old_price,
        p.is_published, p.is_custom, p.created_at, p.quantity, p.unit,
        p.brand,
        pg.category_id, pg.company_id, pg.source_category_norm,
        comp.name AS company_name,
        comp.priority_rank AS company_priority_rank,{_FEED_RANK_SQL}        c.name  AS category_name,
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
        comp.is_published AS comp_is_published,
        c.is_verified AS category_is_verified,
        comp.is_nationwide,
        COALESCE((
            SELECT array_agg(cc.city_id)
            FROM mydb.city_company cc
            WHERE cc.company_id = pg.company_id
        ), ARRAY[]::int[]) AS city_ids,
{_SEARCH_ATTRIBUTES_SQL}{_PRODUCT_IMAGES_SQL}{_ROOM_PRIORITIES_SQL}
    FROM mydb.products p
    JOIN mydb.productgroup pg ON p.group_id = pg.id
    LEFT JOIN mydb.categories c ON pg.category_id = c.id
    LEFT JOIN mydb.categories pc ON c.parent_id = pc.id
    LEFT JOIN LATERAL (
        SELECT COALESCE(pi2.thumbnail_url, pi2.image_url) AS thumbnail_url,
               pi2.image_url AS original_image_url
        FROM mydb.product_images pi2
        WHERE pi2.product_id = p.id
        ORDER BY pi2.sort_order ASC NULLS LAST, pi2.id ASC
        LIMIT 1
    ) pi ON true
    LEFT JOIN mydb.companies comp ON pg.company_id = comp.id
    LEFT JOIN mydb.users u_comp ON comp.user_id = u_comp.id
    WHERE p.id = $1
      AND p.deleted_at IS NULL
      AND (comp.id IS NULL OR u_comp.deleted_at IS NULL)
"""

_COMPANY_PRODUCTS_QUERY = f"""
    SELECT
        p.id, p.name, p.description, p.sku, p.price, p.old_price,
        p.is_published, p.is_custom, p.created_at, p.quantity, p.unit,
        p.brand,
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
        comp.is_published AS comp_is_published,
        c.is_verified AS category_is_verified,
        comp.is_nationwide,
        COALESCE((
            SELECT array_agg(cc.city_id)
            FROM mydb.city_company cc
            WHERE cc.company_id = pg.company_id
        ), ARRAY[]::int[]) AS city_ids,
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
    WHERE pg.company_id = $1
      AND p.deleted_at IS NULL
      AND (comp.id IS NULL OR u_comp.deleted_at IS NULL)
    ORDER BY p.id
"""

# Форма 3 — для выборок из части товаров, где их сотни и тысячи: окно считается
# один раз по ВСЕМ живым товарам затронутых компаний (CTE company_rank), а
# выбранные строки берут из него свою позицию. Форма 2 на таком объёме
# пересчитывала каталог компании заново на каждую строку: тысяча групп
# компании 17 читалась 15,5 с против 0,6 с без ранга. Значение то же, что у
# формы 2 — «живых товаров компании новее этого, плюс один», — а товар без
# компании (в окно не попадает, IN не находит NULL) уходит в форму 2.
_FEED_RANK_CTE_SQL = """
    WITH company_rank AS MATERIALIZED (
        SELECT p2.id,
               ROW_NUMBER() OVER (
                   PARTITION BY pg2.company_id
                   ORDER BY p2.created_at DESC, p2.id DESC
               ) AS pos
        FROM mydb.products p2
        JOIN mydb.productgroup pg2 ON p2.group_id = pg2.id
        WHERE p2.deleted_at IS NULL
          AND pg2.company_id IN ({companies})
    )"""
_FEED_RANK_FROM_CTE_SQL = _FEED_RANK_SQL.replace(
    "        (\n            SELECT COUNT(*) + 1",
    "        COALESCE(rk.pos, (\n            SELECT COUNT(*) + 1",
).replace(") * ", ")) * ")
_COMPANIES_JOIN_SQL = "LEFT JOIN mydb.companies comp ON pg.company_id = comp.id"


def _subset_products_query(companies_sql: str, where_sql: str) -> str:
    """Запрос товаров-подмножества с рангом формы 3; see _FEED_RANK_CTE_SQL."""
    return _FEED_RANK_CTE_SQL.format(companies=companies_sql) + (
        _COMPANY_PRODUCTS_QUERY
        .replace(_FEED_RANK_WINDOW_SQL, _FEED_RANK_FROM_CTE_SQL)
        .replace("WHERE pg.company_id = $1", where_sql)
        .replace(
            _COMPANIES_JOIN_SQL,
            f"{_COMPANIES_JOIN_SQL}\n    LEFT JOIN company_rank rk ON rk.id = p.id",
        )
    )


_GROUPS_PRODUCTS_QUERY = _subset_products_query(
    "SELECT pg3.company_id FROM mydb.productgroup pg3 WHERE pg3.id = ANY($1::int[])",
    "WHERE pg.id = ANY($1::int[])",
)

# Товары компании по списку id — точечная переиндексация после импорта.
_COMPANY_IDS_PRODUCTS_QUERY = _subset_products_query(
    "$1",
    "WHERE pg.company_id = $1 AND p.id = ANY($2::int[])",
)

_BATCH_SIZE = 100
_GROUP_PRODUCT_IDS_QUERY = """
    SELECT id
    FROM mydb.products
    WHERE group_id = $1
    ORDER BY id
"""


async def fetch_and_upsert_product(pool: asyncpg.Pool, product_id: int) -> None:
    """Получает полные данные продукта из БД и индексирует в Typesense."""
    try:
        row = await pool.fetchrow(_PRODUCT_QUERY, product_id)
        if not row:
            # Товар отсутствует или soft-deleted → убираем из индекса (идемпотентно).
            logger.info(
                f"Typesense: продукт {product_id} не найден/удалён, удаляем из индекса"
            )
            await delete_product(product_id)
        else:
            doc = product_to_doc(dict(row))
            client = get_typesense_client()
            await asyncio.to_thread(
                client.collections["products"].documents.upsert, doc
            )
    except Exception as e:
        logger.warning(f"Typesense: ошибка синхронизации продукта {product_id}: {e}")
    await _resync_projects_of_products(pool, [product_id])


async def delete_product(product_id: int) -> None:
    """Удаляет документ продукта из Typesense."""
    try:
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["products"].documents[str(product_id)].delete
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка удаления продукта {product_id}: {e}")


async def resync_product_group_products(pool: asyncpg.Pool, group_id: int) -> None:
    """
    Переиндексирует все товары группы в Typesense.

    Используется при смене category_id у productgroup, чтобы обновить category_id/category_ids
    в документах products.
    """
    try:
        rows = await pool.fetch(_GROUP_PRODUCT_IDS_QUERY, group_id)
        if not rows:
            logger.info(f"Typesense: в группе {group_id} нет продуктов для ресинхронизации")
            return

        logger.info(f"Typesense: ресинхронизация {len(rows)} продуктов группы {group_id}")
        for row in rows:
            await fetch_and_upsert_product(pool, row["id"])
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка ресинхронизации продуктов группы {group_id}: {e}"
        )


async def _fetch_product_rows(pool: asyncpg.Pool, query: str, *args: Any) -> list:
    """Выборка товаров для индекса — без JIT.

    Запросы индекса дорогие по оценке планировщика (подзапросы на каждую
    строку) и перешагивают `jit_above_cost`, а исполняются индексными
    поисками, которым компиляция ничего не даёт. На сотне товаров компании 17
    JIT занимал 2,5 с из 2,6; весь её каталог — 3,8 с против 1,25 с без него.
    `SET LOCAL` живёт до конца транзакции и соседние запросы не трогает.
    """
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("SET LOCAL jit = off")
            return await conn.fetch(query, *args)


# Сколько id влезает в один filter_by при удалении лишних документов.
# id — это число до 6 знаков, 500 штук дают фильтр около 3.5 КБ.
_DELETE_ID_CHUNK = 500


async def _export_product_ids(client, ts_filter: str) -> set[str]:
    """Возвращает id всех документов products, попадающих под фильтр.

    Один потоковый запрос вместо постраничного поиска: даже у самого крупного
    поставщика это несколько тысяч строк вида {"id":"12345"} — сотня килобайт.
    """
    raw = await asyncio.to_thread(
        client.collections["products"].documents.export,
        {"filter_by": ts_filter, "include_fields": "id"},
    )
    return {json.loads(line)["id"] for line in raw.splitlines() if line}


async def _resync_products(
    pool: asyncpg.Pool,
    query: str,
    arg: Any,
    ts_filter: str,
    label: str,
) -> bool:
    """
    Приводит срез products в Typesense в соответствие с БД: upsert, затем
    удаление того, чего в БД уже нет.

    Возвращает, принял ли индекс срез целиком. Ошибки по-прежнему не
    поднимаются (вызывают это и из фоновых задач), но вызывающий, которому
    важен исход, — истечение скидки компании — может повторить проход.

    Порядок принципиален. Раньше было наоборот — delete по filter_by, потом
    заливка, — и между этими двумя шагами товаров компании в выдаче не
    существовало вовсе. Дыра была не только временной: удаление и заливка
    жили под одним try, поэтому любая ошибка после удаления оставляла срез
    пустым навсегда (см. get_typesense_bulk_client — так пропал каталог
    компании 16). Здесь верхняя граница потери — устаревший документ, который
    ещё немного повисит в индексе до следующего прохода.

    Лишнее считается диффом: id, которые есть в индексе под фильтром, но
    которых нет в выборке из БД. Дифф, а не «удалить всё и залить заново»,
    потому что удалять обычно нечего — импорт меняет десятки товаров из тысяч,
    и переписывать весь срез ради них незачем.

    Удаление пропускается целиком, если хоть один батч не залился: непринятый
    документ неотличим от лишнего, и удаление добило бы живой товар вместо
    того, чтобы дать следующему проходу его починить.
    """
    try:
        rows = await _fetch_product_rows(pool, query, arg)
        client = get_typesense_bulk_client()

        logger.info(f"Typesense: ресинхронизация {len(rows)} продуктов {label}")

        ok = errors = 0
        indexed: set[str] = set()
        for i in range(0, len(rows), _BATCH_SIZE):
            batch = rows[i : i + _BATCH_SIZE]
            docs = [product_to_doc(dict(r)) for r in batch]
            try:
                results = await asyncio.to_thread(
                    client.collections["products"].documents.import_,
                    docs,
                    {"action": "upsert"},
                )
            except Exception as e:
                errors += len(batch)
                logger.warning(f"Typesense: ошибка батча {label}: {e}")
                continue
            for idx, r in enumerate(results):
                if r.get("success") is False or "error" in r:
                    errors += 1
                    logger.warning(
                        f"Typesense: ошибка документа id={docs[idx].get('id')}: {r.get('error')}"
                    )
                else:
                    ok += 1
                    indexed.add(docs[idx]["id"])

        if errors:
            logger.warning(
                f"Typesense: {label} — {ok} ок, {errors} ошибок; "
                "удаление лишних документов пропущено"
            )
            return False

        stale = sorted(await _export_product_ids(client, ts_filter) - indexed)
        if stale:
            # Опустошение среза законно (компания удалила весь каталог), но это
            # же и симптом сломавшейся выборки из БД — поэтому громко в лог.
            level = logger.warning if not indexed else logger.info
            level(f"Typesense: {label} — удаляем {len(stale)} лишних документов")
            for i in range(0, len(stale), _DELETE_ID_CHUNK):
                chunk = stale[i : i + _DELETE_ID_CHUNK]
                await asyncio.to_thread(
                    client.collections["products"].documents.delete,
                    {"filter_by": f"id:[{','.join(chunk)}]"},
                )

        logger.info(f"Typesense: {label} — {ok} ок, удалено {len(stale)}")
        return True
    except Exception as e:
        logger.warning(f"Typesense: ошибка bulk-ресинхронизации продуктов {label}: {e}")
        return False


# Полные проходы одной компании идут строго по очереди. Проход читает базу в
# начале, а пишет в индекс секунды спустя: два одновременных (поставили скидку
# и тут же сняли) могли закончиться в обратном порядке, и запоздавший первый
# оставлял в поиске цену со скидкой, которой уже нет. В очереди тот, кто начал
# позже, и читает позже, и пишет последним. Блокировка в памяти процесса:
# api-server работает одним воркером; при нескольких она сузит окно, но не
# закроет его.
_company_resync_locks: dict[int, asyncio.Lock] = {}


async def resync_company_products(pool: asyncpg.Pool, company_id: int) -> bool:
    """
    Повторно индексирует все продукты компании в Typesense.

    Вызывается после импорта и при изменении companies.is_verified.
    Возвращает, принял ли индекс каталог целиком.
    """
    lock = _company_resync_locks.setdefault(company_id, asyncio.Lock())
    try:
        async with lock:
            accepted = await _resync_products(
                pool,
                _COMPANY_PRODUCTS_QUERY,
                company_id,
                f"company_id:={company_id}",
                f"компании {company_id}",
            )
    finally:
        # Никто не ждёт — запись не нужна: словарь не должен расти с числом компаний.
        if not lock.locked() and not getattr(lock, "_waiters", None):
            _company_resync_locks.pop(company_id, None)
    # Видимость товаров компании могла смениться целиком (верификация, публикация,
    # удаление аккаунта) — вместе с числом товаров в её интерьерах.
    await resync_projects_with_company_products(pool, company_id)
    return accepted


# Замер на компании 17 (3892 товара, JIT выключен, с заливкой в Typesense):
# полный проход — 7,3 с (~1,9 мс на товар каталога), точечный — 0,18 с на 50
# товаров, 0,87 с на 500, 2,95 с на 1900 (~1,55 мс на товар). Точечный дешевле
# на любой доле, поэтому порог не про цену: полный проход вдобавок выравнивает
# feed_rank у старых товаров и снимает лишние документы, и когда изменилось
# почти всё, эти несколько секунд разницы того стоят.
REINDEX_TARGETED_MAX_SHARE = 0.8
# Сколько id за один запрос: у поставщика бывает девятнадцать тысяч товаров,
# а окно ранга пересчитывается на каждую пачку — это десятки миллисекунд.
_REINDEX_IDS_CHUNK = 2000

_COMPANY_LIVE_PRODUCTS_COUNT_QUERY = """
    SELECT count(*)
    FROM mydb.products p
    JOIN mydb.productgroup pg ON p.group_id = pg.id
    WHERE pg.company_id = $1
      AND p.deleted_at IS NULL
"""


async def plan_company_products_reindex(
    pool: asyncpg.Pool, company_id: int, changed: int, *, full: bool = False
) -> str:
    """Как обновить индекс после импорта: `none`, `targeted` или `full`.

    Решение принимается в запросе, а работа идёт фоном: импортёр пишет режим в
    итог задачи, а один count по индексу компании дешевле самой переиндексации.
    """
    if full:
        return "full"
    if changed <= 0:
        return "none"
    catalog = await pool.fetchval(_COMPANY_LIVE_PRODUCTS_COUNT_QUERY, company_id)
    if changed > (catalog or 0) * REINDEX_TARGETED_MAX_SHARE:
        return "full"
    return "targeted"


async def reindex_company_product_ids(
    pool: asyncpg.Pool, company_id: int, product_ids: list[int], *, rerank: bool = False
) -> None:
    """Привести к БД документы этих товаров компании: upsert живых, удаление остальных.

    Id без живой строки в этой компании — удалённый импортом (или кем угодно)
    товар: его документ снимается. Удаление ограничено `company_id`, так что
    чужой id, попавший в список по ошибке, чужой документ не тронет. Если
    выборка упала, не удаляется ничего: непрочитанный товар неотличим от
    удалённого. Ошибка документа при заливке удалению не мешает — удаляются
    только те id, которых в БД нет вовсе.

    `rerank` — импорт создал или удалил товары: позиции в ленте сдвинулись у
    всего каталога компании, а не только у этих id. Новый товар получает
    место 1, и без пересчёта старые остаются на прежних местах вперемешку с
    ним. Раньше это выравнивал полный ресинк после каждого `finalize`; частичный
    апдейт одних рангов — 2,3 с на компании 17 против 7,3 с полного прохода.
    """
    ids = sorted(set(product_ids))
    label = f"компании {company_id} ({len(ids)} товаров точечно)"
    try:
        client = get_typesense_bulk_client()
        found: set[str] = set()
        ok = errors = 0
        for i in range(0, len(ids), _REINDEX_IDS_CHUNK):
            chunk = ids[i : i + _REINDEX_IDS_CHUNK]
            rows = await _fetch_product_rows(
                pool, _COMPANY_IDS_PRODUCTS_QUERY, company_id, chunk
            )
            for j in range(0, len(rows), _BATCH_SIZE):
                docs = [product_to_doc(dict(r)) for r in rows[j : j + _BATCH_SIZE]]
                found.update(d["id"] for d in docs)
                try:
                    results = await asyncio.to_thread(
                        client.collections["products"].documents.import_,
                        docs,
                        {"action": "upsert"},
                    )
                except Exception as e:
                    errors += len(docs)
                    logger.warning(f"Typesense: ошибка батча {label}: {e}")
                    continue
                for idx, r in enumerate(results):
                    if r.get("success") is False or "error" in r:
                        errors += 1
                        logger.warning(
                            f"Typesense: ошибка документа id={docs[idx].get('id')}: {r.get('error')}"
                        )
                    else:
                        ok += 1

        gone = [str(pid) for pid in ids if str(pid) not in found]
        for i in range(0, len(gone), _DELETE_ID_CHUNK):
            chunk = gone[i : i + _DELETE_ID_CHUNK]
            await asyncio.to_thread(
                client.collections["products"].documents.delete,
                {"filter_by": f"id:[{','.join(chunk)}] && company_id:={company_id}"},
            )
        logger.info(
            f"Typesense: {label} — {ok} ок, {errors} ошибок, снято {len(gone)}"
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка точечной переиндексации {label}: {e}")
    await _resync_projects_of_products(pool, ids)
    if rerank:
        # Отдельно от переиндексации: сбой заливки документов не повод оставлять
        # ранги сдвинутыми, и наоборот.
        try:
            await _refresh_company_feed_rank(pool, company_id)
        except Exception as e:
            logger.warning(f"Typesense: не пересчитаны ранги компании {company_id}: {e}")


# Только сортировочные поля: для частичного апдейта не нужны ни картинки, ни
# атрибуты, ни имена предков из _COMPANY_PRODUCTS_QUERY. Рекурсивный обход
# категорий здесь всё же есть — room_rank_* выводится из feed_rank и обязан
# пересчитаться вместе с ним, иначе в комнатах остался бы старый порядок.
_COMPANY_FEED_RANK_QUERY = f"""
    SELECT
        p.id,{_FEED_RANK_WINDOW_SQL}{_ROOM_PRIORITIES_SQL}
    FROM mydb.products p
    JOIN mydb.productgroup pg ON p.group_id = pg.id
    LEFT JOIN mydb.companies comp ON pg.company_id = comp.id
    LEFT JOIN mydb.users u_comp ON comp.user_id = u_comp.id
    WHERE pg.company_id = $1
      AND p.deleted_at IS NULL
      AND (comp.id IS NULL OR u_comp.deleted_at IS NULL)
"""


async def _refresh_company_feed_rank(pool: asyncpg.Pool, company_id: int) -> None:
    """
    Пересчитывает feed_rank у всех товаров компании частичным импортом.

    feed_rank зависит от priority_rank как множитель, поэтому одним PATCH по
    filter_by его не обновить — у каждого товара своё значение. Импорт с
    action="update" шлёт только {id, feed_rank}, не трогая остальные поля и не
    удаляя документы: дыры в выдаче, в отличие от resync_company_products, не
    возникает.
    """
    rows = await _fetch_product_rows(pool, _COMPANY_FEED_RANK_QUERY, company_id)
    if not rows:
        return

    client = get_typesense_client()
    patches = [
        {
            "id": str(r["id"]),
            "feed_rank": float(r["feed_rank"]),
            **build_room_fields(dict(r)),
        }
        for r in rows
        if r["feed_rank"] is not None
    ]
    for i in range(0, len(patches), _BATCH_SIZE):
        await asyncio.to_thread(
            client.collections["products"].documents.import_,
            patches[i : i + _BATCH_SIZE],
            {"action": "update"},
        )
    logger.info(
        f"Typesense: feed_rank и room_rank_* пересчитаны для {len(patches)} "
        f"товаров компании {company_id}"
    )


async def update_company_priority_rank(
    pool: asyncpg.Pool, company_id: int, priority_rank: int | None
) -> None:
    """
    Обновляет company_priority_rank и feed_rank во всех товарах компании, не
    удаляя документы.

    Смена кураторского приоритета компании меняет в её товарах только сортировочные
    поля — полный resync_company_products здесь не нужен и вреден: он сначала
    удаляет все документы компании, и на время переливки товары пропадают из
    выдачи. Здесь же один PATCH по filter_by проставляет company_priority_rank всем
    товарам сразу, а feed_rank (у каждого товара своё значение) доливается
    частичным импортом.

    priority_rank=None снимает поле (компания выпала из кураторского списка);
    feed_rank при этом пересчитывается со штрафом по умолчанию, а не исчезает —
    товары остаются в ленте, просто дальше.
    """
    try:
        client = get_typesense_client()
        result = await asyncio.to_thread(
            client.collections["products"].documents.update,
            {"company_priority_rank": priority_rank},
            {"filter_by": f"company_id:={company_id}"},
        )
        logger.info(
            f"Typesense: company_priority_rank компании {company_id} → {priority_rank}, "
            f"обновлено документов: {result.get('num_updated')}"
        )
        await _refresh_company_feed_rank(pool, company_id)
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка обновления company_priority_rank компании {company_id}: {e}"
        )


_CATEGORY_PRODUCTS_QUERY = f"""
    SELECT
        p.id, p.name, p.description, p.sku, p.price, p.old_price,
        p.is_published, p.is_custom, p.created_at, p.quantity, p.unit,
        p.brand,
        pg.category_id, pg.company_id, pg.source_category_norm,
        comp.name AS company_name,
        comp.priority_rank AS company_priority_rank,{_FEED_RANK_SQL}        c.name  AS category_name,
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
        comp.is_published AS comp_is_published,
        c.is_verified AS category_is_verified,
        comp.is_nationwide,
        COALESCE((
            SELECT array_agg(cc.city_id)
            FROM mydb.city_company cc
            WHERE cc.company_id = pg.company_id
        ), ARRAY[]::int[]) AS city_ids,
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
    WHERE pg.category_id = $1
      AND p.deleted_at IS NULL
      AND (comp.id IS NULL OR u_comp.deleted_at IS NULL)
    ORDER BY p.id
"""


async def resync_category_products(pool: asyncpg.Pool, category_id: int) -> None:
    """
    Повторно индексирует все продукты категории в Typesense.

    Вызывается при смене is_verified категории (оно входит в is_public товаров),
    после объединения (цель), отката объединения и отклонения с перенаправлением.

    Тот же путь, что у компании (_resync_products): upsert через bulk-клиент,
    затем удаление диффа. Раньше здесь было delete по фильтру, а потом заливка
    клиентом request-path с таймаутом 5 с — 2026-09-13 проходка «Освещения»
    сделала 27 объединений подряд, удаление у крупных целей не уложилось в 5 с,
    исключение оборвало функцию до заливки, а Typesense удаление довёл: у десяти
    категорий в выдаче осталось 0 товаров до полной переиндексации. При
    объединении документы источника дифф не трогает и трогать не должен: id
    документа — id товара, upsert перезаписывает им категорию на месте.
    """
    await _resync_products(
        pool,
        _CATEGORY_PRODUCTS_QUERY,
        category_id,
        f"category_id:={category_id}",
        f"категории {category_id}",
    )


# Сколько групп за один запрос: у поставщика бывает тысяча товаров в папке.
_GROUP_CHUNK = 500


async def resync_product_groups(pool: asyncpg.Pool, group_ids: list[int]) -> None:
    """Переиндексировать товары этих групп — после присвоения/снятия категории.

    Upsert, а не delete+import: документ меняет категорию и публичность на месте,
    и в кабинете не образуется дыры на время переливки.

    Каждая пачка групп — со своим try: папка на тысячу товаров идёт несколькими
    пачками, и один сбой Typesense (или БД) на первой не должен оставлять
    остальные товары со старой категорией в индексе до следующего ресинка.

    Bulk-клиент: папка поставщика — это сотни товаров, батч по 100 документов с
    галереями и атрибутами под нагрузкой не укладывается в 5 с request-path.
    """
    try:
        client = get_typesense_bulk_client()
    except Exception as e:
        logger.warning(f"Typesense: клиент недоступен, группы {group_ids[:5]}… не переиндексированы: {e}")
        return

    ok = errors = 0
    for i in range(0, len(group_ids), _GROUP_CHUNK):
        chunk = group_ids[i : i + _GROUP_CHUNK]
        try:
            rows = await _fetch_product_rows(pool, _GROUPS_PRODUCTS_QUERY, chunk)
        except Exception as e:
            logger.warning(f"Typesense: не прочитаны товары групп {chunk[:5]}…: {e}")
            continue
        for j in range(0, len(rows), _BATCH_SIZE):
            docs = [product_to_doc(dict(r)) for r in rows[j : j + _BATCH_SIZE]]
            try:
                results = await asyncio.to_thread(
                    client.collections["products"].documents.import_, docs, {"action": "upsert"}
                )
            except Exception as e:
                errors += len(docs)
                logger.warning(f"Typesense: ошибка батча групп {chunk[:5]}…: {e}")
                continue
            for idx, r in enumerate(results):
                if r.get("success") is False or "error" in r:
                    errors += 1
                    logger.warning(
                        f"Typesense: ошибка документа id={docs[idx].get('id')}: {r.get('error')}"
                    )
                else:
                    ok += 1
    logger.info(f"Typesense: товары {len(group_ids)} групп — {ok} ок, {errors} ошибок")
    # Категория у группы появилась или пропала — товар без категории в интерьере
    # не показывается.
    await _resync_projects_of_groups(pool, group_ids)


# Товары поддерева переданных категорий — для ресинхронизации room_ids
# при изменении привязки категорий к комнате.
_SUBTREE_PRODUCTS_QUERY = f"""
    WITH RECURSIVE subtree(id) AS (
        SELECT id FROM mydb.categories WHERE id = ANY($1::int[])
        UNION ALL
        SELECT c.id FROM mydb.categories c JOIN subtree s ON c.parent_id = s.id
    )
    SELECT
        p.id, p.name, p.description, p.sku, p.price, p.old_price,
        p.is_published, p.is_custom, p.created_at, p.quantity, p.unit,
        p.brand,
        pg.category_id, pg.company_id, pg.source_category_norm,
        comp.name AS company_name,
        comp.priority_rank AS company_priority_rank,{_FEED_RANK_SQL}        c.name  AS category_name,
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
        comp.is_published AS comp_is_published,
        c.is_verified AS category_is_verified,
        comp.is_nationwide,
        COALESCE((
            SELECT array_agg(cc.city_id)
            FROM mydb.city_company cc
            WHERE cc.company_id = pg.company_id
        ), ARRAY[]::int[]) AS city_ids,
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
    WHERE pg.category_id IN (SELECT id FROM subtree)
      AND p.deleted_at IS NULL
      AND (comp.id IS NULL OR u_comp.deleted_at IS NULL)
    ORDER BY p.id
"""


async def resync_room_category_products(
    pool: asyncpg.Pool, category_ids: list[int]
) -> None:
    """
    Переиндексирует все товары, затронутые изменением привязки категорий к комнате.

    Привязка комнаты к категории распространяется на всё поддерево этой категории,
    поэтому при добавлении/удалении связи нужно обновить room_ids у всех товаров
    в поддереве переданных категорий. Документы апсёртятся (полная замена),
    так что снятие room_id у товара отрабатывает корректно.

    Bulk-клиент: поддерево бывает целой веткой каталога (перевес «Освещения» в
    корень — 5,8 тыс. товаров), и батчи под 5-секундным таймаутом request-path
    отваливались один за другим, оставляя у товаров старых предков.
    """
    if not category_ids:
        return
    try:
        client = get_typesense_bulk_client()
        rows = await pool.fetch(_SUBTREE_PRODUCTS_QUERY, list(category_ids))
        if not rows:
            logger.info(
                f"Typesense: нет товаров для ресинхронизации room_ids (категории {category_ids})"
            )
            return

        logger.info(
            f"Typesense: ресинхронизация room_ids у {len(rows)} товаров (категории {category_ids})"
        )

        ok = errors = 0
        for i in range(0, len(rows), _BATCH_SIZE):
            batch = rows[i : i + _BATCH_SIZE]
            docs = [product_to_doc(dict(r)) for r in batch]
            try:
                results = await asyncio.to_thread(
                    client.collections["products"].documents.import_,
                    docs,
                    {"action": "upsert"},
                )
                for idx, r in enumerate(results):
                    if r.get("success") is False or "error" in r:
                        errors += 1
                        logger.warning(
                            f"Typesense: ошибка документа id={docs[idx].get('id')}: {r.get('error')}"
                        )
                    else:
                        ok += 1
            except Exception as e:
                errors += len(batch)
                logger.warning(f"Typesense: ошибка батча ресинхронизации room_ids: {e}")

        logger.info(f"Typesense: ресинхронизация room_ids — {ok} ок, {errors} ошибок")
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка ресинхронизации room_ids (категории {category_ids}): {e}"
        )


# ─── Specialists ──────────────────────────────────────────────────────────────

# Работы мастера для документа: по ним его находят («протекает кран» — алиас
# работы словаря, а не слово из «о себе»). В текст идут названия и алиасы всех
# его работ, канон и сырые: мастер, написавший «установка смесителя» своими
# словами, должен находиться по «смеситель» уже сегодня, до решения админа.
# work_ids — только канон: фасет на будущий фильтр «что нужно сделать».
# Только по специализациям, которые у мастера есть сейчас, — как и на карточке.
# Один фрагмент на синк и реиндекс: две копии разошлись бы.
_SPECIALIST_WORKS_SQL = """
        (
            SELECT string_agg(t.word, E'\\n')
            FROM (
                SELECT mw.name AS word
                FROM mydb.specialist_works sw
                JOIN mydb.master_works mw ON mw.id = sw.work_id
                JOIN mydb.specialist_specializations sws
                  ON sws.specialist_id = sw.specialist_id
                 AND sws.specialization_id = mw.specialization_id
                WHERE sw.specialist_id = s.id
                UNION ALL
                SELECT unnest(mw.aliases) AS word
                FROM mydb.specialist_works sw
                JOIN mydb.master_works mw ON mw.id = sw.work_id
                JOIN mydb.specialist_specializations sws
                  ON sws.specialist_id = sw.specialist_id
                 AND sws.specialization_id = mw.specialization_id
                WHERE sw.specialist_id = s.id
            ) t
        ) AS works_text,
        (
            SELECT array_agg(mw.id ORDER BY mw.id)
            FROM mydb.specialist_works sw
            JOIN mydb.master_works mw ON mw.id = sw.work_id
            JOIN mydb.specialist_specializations sws
              ON sws.specialist_id = sw.specialist_id
             AND sws.specialization_id = mw.specialization_id
            WHERE sw.specialist_id = s.id AND mw.is_canonical
        ) AS work_ids,
        (
            SELECT COUNT(*)
            FROM mydb.specialist_works sw
            WHERE sw.specialist_id = s.id AND sw.price_from IS NOT NULL
        ) AS priced_works_count,
"""

_SPECIALIST_QUERY = f"""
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
    LEFT JOIN mydb.users u ON u.id = s.user_id
    LEFT JOIN mydb.companies comp ON s.company_id = comp.id
    LEFT JOIN mydb.specialist_specializations ss ON ss.specialist_id = s.id
    LEFT JOIN mydb.specializations sp ON sp.id = ss.specialization_id
    LEFT JOIN mydb.specialist_segments ssg ON ssg.specialist_id = s.id
    LEFT JOIN mydb.segments seg ON seg.id = ssg.segment_id
    LEFT JOIN mydb.city_specialist cs ON cs.specialist_id = s.id
    WHERE s.id = $1 AND s.deleted_at IS NULL
      AND (s.user_id IS NULL OR u.deleted_at IS NULL)
    GROUP BY s.id, s.full_name, s.about, s.role, s.experience_years,
             s.avatar_thumbnail, s.is_active, s.is_published, s.is_verified, s.is_nationwide,
             s.priority_rank, s.availability_status, s.busy_until, s.availability_confirmed_at,
             comp.name
"""


_SPECIALIST_SYNC_LOCK_NAMESPACE = 0x5453
_SPECIALIST_SYNC_ATTEMPTS = 3
_SPECIALIST_SYNC_RETRY_BASE_SECONDS = 0.1


async def _delete_specialist_document(specialist_id: int) -> None:
    client = get_typesense_client()
    try:
        await asyncio.to_thread(
            client.collections["specialists"].documents[str(specialist_id)].delete
        )
    except ObjectNotFound:
        pass


async def _sync_specialist_once(pool: asyncpg.Pool, specialist_id: int) -> None:
    async with pool.acquire() as connection:
        await connection.fetchval(
            "SELECT pg_advisory_lock($1, $2)",
            _SPECIALIST_SYNC_LOCK_NAMESPACE,
            specialist_id,
        )
        try:
            row = await connection.fetchrow(_SPECIALIST_QUERY, specialist_id)
            if not row:
                await _delete_specialist_document(specialist_id)
                return

            row_dict = dict(row)
            doc = specialist_to_doc(
                row_dict,
                list(row_dict.get("specializations") or []),
                list(row_dict.get("segments") or []),
            )
            client = get_typesense_client()
            await asyncio.to_thread(
                client.collections["specialists"].documents.upsert,
                doc,
            )
        finally:
            await connection.fetchval(
                "SELECT pg_advisory_unlock($1, $2)",
                _SPECIALIST_SYNC_LOCK_NAMESPACE,
                specialist_id,
            )


async def fetch_and_upsert_specialist(pool: asyncpg.Pool, specialist_id: int) -> bool:
    """Сериализованно синхронизировать специалиста с повтором временных ошибок."""
    for attempt in range(1, _SPECIALIST_SYNC_ATTEMPTS + 1):
        try:
            await _sync_specialist_once(pool, specialist_id)
            return True
        except Exception as error:
            if attempt == _SPECIALIST_SYNC_ATTEMPTS:
                logger.error(
                    "Typesense: синхронизация специалиста %s не удалась после %s попыток: %s",
                    specialist_id,
                    attempt,
                    error,
                    exc_info=True,
                )
                return False
            delay = _SPECIALIST_SYNC_RETRY_BASE_SECONDS * (2 ** (attempt - 1))
            logger.warning(
                "Typesense: ошибка синхронизации специалиста %s (попытка %s/%s): %s; "
                "повтор через %.1f с",
                specialist_id,
                attempt,
                _SPECIALIST_SYNC_ATTEMPTS,
                error,
                delay,
            )
            await asyncio.sleep(delay)

    return False


async def fetch_and_upsert_specialists(
    pool: asyncpg.Pool,
    specialist_ids: list[int],
    batch_size: int = 50,
) -> tuple[int, int]:
    """Синхронизировать специалистов пачками с ограниченной конкурентностью."""
    if batch_size < 1:
        raise ValueError("batch_size должен быть больше нуля")

    results: list[bool] = []
    unique_ids = list(dict.fromkeys(specialist_ids))
    for start in range(0, len(unique_ids), batch_size):
        batch = unique_ids[start : start + batch_size]
        results.extend(
            await asyncio.gather(
                *(fetch_and_upsert_specialist(pool, specialist_id) for specialist_id in batch)
            )
        )

    succeeded = sum(results)
    return succeeded, len(results) - succeeded


_SPECIALIST_RECONCILE_QUERY = """
    SELECT s.id
    FROM mydb.specialists s
    LEFT JOIN mydb.users u ON u.id = s.user_id
    WHERE s.deleted_at IS NULL
      AND (s.user_id IS NULL OR u.deleted_at IS NULL)
    ORDER BY s.id
"""


async def reconcile_specialists(pool: asyncpg.Pool) -> int:
    """Повторно синхронизировать всех актуальных специалистов из PostgreSQL."""
    rows = await pool.fetch(_SPECIALIST_RECONCILE_QUERY)
    specialist_ids = [row["id"] for row in rows]
    succeeded, failed = await fetch_and_upsert_specialists(pool, specialist_ids)
    logger.info(
        "Typesense: reconciliation специалистов завершён: %s успешно, %s ошибок",
        succeeded,
        failed,
    )
    return succeeded


async def _typesense_is_healthy() -> bool:
    """Один health-check Typesense. Любая ошибка трактуется как «недоступен»."""
    try:
        client = get_typesense_client()
        return await asyncio.to_thread(client.operations.is_healthy)
    except Exception:
        return False


async def specialist_reconciliation_loop(
    pool: asyncpg.Pool,
    interval_seconds: float = 3600,
) -> None:
    """Сверять индекс сразу после старта и затем раз в час.

    Перед проходом один раз проверяем здоровье Typesense: если он лежит целиком
    (холодный старт, «Not Ready or Lagging», недоступность), нет смысла перебирать
    всех специалистов с ретраями — исход заранее известен, а лог засыпается
    варнингами. Пропускаем проход одной строкой и ждём следующего тика. Точечные
    ретраи внутри синхронизации остаются для транзиентных блипов при живом сервере.
    """
    while True:
        try:
            if await _typesense_is_healthy():
                await reconcile_specialists(pool)
            else:
                logger.warning(
                    "Typesense: недоступен, пропускаем reconciliation специалистов "
                    "до следующего тика"
                )
        except Exception as error:
            logger.error(
                "Typesense: reconciliation специалистов завершился ошибкой: %s",
                error,
                exc_info=True,
            )
        await asyncio.sleep(interval_seconds)


async def delete_specialist(
    specialist_id: int,
    pool: asyncpg.Pool | None = None,
) -> bool:
    """Удалить специалиста, сериализовав операцию с конкурентными upsert."""
    for attempt in range(1, _SPECIALIST_SYNC_ATTEMPTS + 1):
        try:
            if pool is None:
                await _delete_specialist_document(specialist_id)
            else:
                async with pool.acquire() as connection:
                    await connection.fetchval(
                        "SELECT pg_advisory_lock($1, $2)",
                        _SPECIALIST_SYNC_LOCK_NAMESPACE,
                        specialist_id,
                    )
                    try:
                        await _delete_specialist_document(specialist_id)
                    finally:
                        await connection.fetchval(
                            "SELECT pg_advisory_unlock($1, $2)",
                            _SPECIALIST_SYNC_LOCK_NAMESPACE,
                            specialist_id,
                        )
            return True
        except Exception as error:
            if attempt == _SPECIALIST_SYNC_ATTEMPTS:
                logger.error(
                    "Typesense: удаление специалиста %s не удалось после %s попыток: %s",
                    specialist_id,
                    attempt,
                    error,
                    exc_info=True,
                )
                return False
            await asyncio.sleep(_SPECIALIST_SYNC_RETRY_BASE_SECONDS * (2 ** (attempt - 1)))

    return False


# ─── Projects ─────────────────────────────────────────────────────────────────

# feed_slot — позиция проекта в ленте, чередующая реальные интерьеры с нашими,
# созданными в админке: реальный, наш, реальный, наш. Typesense чередовать группы
# не умеет (group_by даёт блоки, а не мозаику), поэтому порядок «запекается» в
# поле при индексации и отдаётся сортировкой feed_slot:asc.
#
# Внутри своей группы (created_by_admin) проект получает позицию по свежести
# r = 0, 1, 2, ..., а слот в общей ленте — r*2 для реального и r*2+1 для нашего:
# 0(R0) 1(A0) 2(R1) 3(A1). Пропорция 1:1 зашита в двойку; для «один наш на каждые
# N-1 реальных» формула была бы (r / (N-1))*N + r % (N-1) и r*N + (N-1).
#
# Ранг считается ОТДЕЛЬНО для публичных и непубличных (PARTITION BY ... is_public):
# черновики специалистов не должны занимать слоты в публичной ленте, иначе
# чередование в ней рвётся ровно на число скрытых проектов. Порядок непубличных
# между собой значения не имеет — их видно только по приватному ключу владельца.
#
# Плата за это — feed_slot НЕ уникален глобально: у публичного и непубличного
# проекта из одной группы created_by_admin ранги считаются независимо и могут
# совпасть (оба получат, например, слот 0). Это не проблема сортировки — паблик-
# и приватная лента никогда не показываются вместе (публичный scoped-ключ всегда
# фильтрует is_public:true), но при отладке через MCP/консоль без этого фильтра
# повторяющиеся значения — ожидаемая картина, а не баг.
#
# Каверза, унаследованная от feed_rank (см. комментарий выше), но НЕ применимая
# здесь: там дубли рангов между полными реиндексами приняты сознательно, потому
# что пересчитывать весь каталог компании на каждую вставку товара дорого. Групп
# проектов на порядки меньше (максимум пара сотен на всю платформу), поэтому
# fetch_and_upsert_project не просто ставит новому проекту его собственный слот,
# а вызывает _refresh_project_group_feed_slot и частичным импортом пересчитывает
# feed_slot всей группы (created_by_admin, is_public) сразу — без этого каждый
# новый самый свежий проект получал бы тот же ранг 0, что уже занят предыдущим
# самым свежим (форма 2 считает позицию только для одного проекта и не двигает
# более старых). Единственное, что всё ещё может дать дубли, — правка `sync.py`
# в обход fetch_and_upsert_project/reindex.
#
# Оставшиеся каверзы:
# - Слоты глобальные, поэтому под фильтром (тип, атрибуты, q) часть выпадает и
#   подряд могут пойти два реальных. Порядок остаётся верным, равномерность —
#   приблизительной; в нефильтрованной ленте работает как задумано.
# - Когда одна из групп кончилась, хвост ленты состоит из оставшейся. Это и есть
#   ожидаемое поведение, отдельно не обрабатывается.


def _project_is_public_sql(project: str, specialist: str) -> str:
    """
    Предикат публичности проекта в SQL — обязан совпадать с project_is_public()
    из visibility.py (админский проект публичен без специалиста, обычный требует
    верифицированного и опубликованного).

    COALESCE обязателен: у проекта без специалиста s.* равны NULL, а NULL в
    PARTITION BY образовал бы третью группу вместо «непубличных».
    """
    return f"""(
        {project}.is_active AND {project}.is_published
        AND (
            {project}.created_by_admin
            OR (
                COALESCE({specialist}.is_verified, false)
                AND COALESCE({specialist}.is_published, true)
            )
        )
    )"""


# Форма 1 — оконная функция. Применима только там, где выбираются ВСЕ проекты
# разом (полный реиндекс): окно считает позицию внутри выборки.
_PROJECT_FEED_SLOT_WINDOW_SQL = f"""
        (ROW_NUMBER() OVER (
            PARTITION BY i.created_by_admin, {_project_is_public_sql("i", "s")}
            ORDER BY i.created_at DESC, i.id DESC
        ) - 1) * 2 + CASE WHEN i.created_by_admin THEN 1 ELSE 0 END AS feed_slot,
"""

# Форма 2 — коррелированный подзапрос, для синхронизации одного проекта: позиция
# нужна среди всех проектов его группы, а не выбранного подмножества. Условия
# отбора (deleted_at у проекта, специалиста и пользователя) обязаны совпадать с
# выборкой полного реиндекса, иначе один и тот же проект получит разные слоты в
# зависимости от того, каким путём попал в индекс.
_PROJECT_FEED_SLOT_SQL = f"""
        (
            SELECT COUNT(*)
            FROM mydb.projects p2
            LEFT JOIN mydb.specialists s2
                   ON s2.id = p2.specialist_id AND s2.deleted_at IS NULL
            LEFT JOIN mydb.users u2 ON s2.user_id = u2.id
            WHERE p2.deleted_at IS NULL
              AND (s2.id IS NULL OR u2.deleted_at IS NULL)
              AND p2.created_by_admin = i.created_by_admin
              AND {_project_is_public_sql("p2", "s2")}
                  = {_project_is_public_sql("i", "s")}
              AND (p2.created_at, p2.id) > (i.created_at, i.id)
        ) * 2 + CASE WHEN i.created_by_admin THEN 1 ELSE 0 END AS feed_slot,
"""

# Товары проекта считаются те, что покажет карточка проекта, а не строки связи.
# `project_products` переживает и мягкое удаление товара импортом, и снятие
# верификации с компании, и снятие товара с публикации — строка связи остаётся
# на месте, а карточка проекта (`repositories/projects._get_products`,
# public_only) такие товары уже не отдаёт. COUNT по связям обещал в индексе
# товары, которых следующий экран не показывает. Правило одно на API и индекс —
# `utils/project_product_sql`. Документ проекта пересчитывается вместе с
# товарами: `_resync_projects_of_products` в конце каждой синхронизации товаров.
#
# Подзапросом, а не джойном: джойн размножает строки под `jsonb_object_agg`
# атрибутов, и число тогда приходится спасать через COUNT(DISTINCT).
_PROJECT_PRODUCT_COUNT_SQL = f"""
        (SELECT count(*)
           FROM mydb.project_products pp
           JOIN mydb.products pr ON pr.id = pp.product_id
          WHERE pp.project_id = i.id
            AND {public_project_product_sql("pr")}) AS product_count,
"""

# Все изображения проекта в порядке галереи (sort_order, затем id) — те же два
# массива и по тем же причинам, что и у товара (см. _PRODUCT_IMAGES_SQL).
# Обложка остаётся отдельным полем thumbnail_url и равна нулевому элементу
# image_thumbnails: подзапрос повторяет ORDER BY того запроса, что её выбирает.
_PROJECT_IMAGES_SQL = """
        COALESCE((
            SELECT array_agg(pj.image_url ORDER BY pj.sort_order ASC, pj.id ASC)
            FROM mydb.project_images pj
            WHERE pj.project_id = i.id
        ), ARRAY[]::text[]) AS image_urls,
        COALESCE((
            SELECT array_agg(COALESCE(NULLIF(pj.thumbnail_url, ''), pj.image_url)
                             ORDER BY pj.sort_order ASC, pj.id ASC)
            FROM mydb.project_images pj
            WHERE pj.project_id = i.id
        ), ARRAY[]::text[]) AS image_thumbnails
"""

_PROJECT_QUERY = f"""
    SELECT
        i.id, i.name, i.description, i.type, i.is_active, i.is_published, i.is_idea,
        i.created_by_admin,
        i.created_at,
        {_PROJECT_FEED_SLOT_SQL}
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
    LEFT JOIN mydb.users u ON u.id = s.user_id
    LEFT JOIN mydb.project_attributes ia ON ia.project_id = i.id
    LEFT JOIN mydb.project_attribute_types iat ON iat.id = ia.project_attribute_type_id
    WHERE i.id = $1
      AND i.deleted_at IS NULL
      AND (s.id IS NULL OR u.deleted_at IS NULL)
    GROUP BY i.id, s.full_name, s.role, s.company_id, s.is_verified, s.is_published
"""


# Только id + позиция: для частичного апдейта остальные поля проекта не нужны.
_PROJECT_GROUP_FEED_SLOT_QUERY = f"""
    SELECT i.id,
        (ROW_NUMBER() OVER (
            ORDER BY i.created_at DESC, i.id DESC
        ) - 1) * 2 + CASE WHEN i.created_by_admin THEN 1 ELSE 0 END AS feed_slot
    FROM mydb.projects i
    LEFT JOIN mydb.specialists s ON s.id = i.specialist_id AND s.deleted_at IS NULL
    LEFT JOIN mydb.users u ON s.user_id = u.id
    WHERE i.deleted_at IS NULL
      AND (s.id IS NULL OR u.deleted_at IS NULL)
      AND i.created_by_admin = $1
      AND {_project_is_public_sql("i", "s")} = $2
"""


async def _refresh_project_group_feed_slot(
    pool: asyncpg.Pool, created_by_admin: bool, is_public: bool
) -> None:
    """
    Пересчитывает feed_slot у всех проектов группы (created_by_admin, is_public)
    частичным импортом.

    Без этого пересчёта форма 2 (коррелированный подзапрос в _PROJECT_FEED_SLOT_SQL)
    даёт каждому новому самому свежему проекту группы ранг 0 — тот же, что уже
    занят предыдущим самым свежим, потому что она считает позицию только для
    синхронизируемого проекта и не в курсе, что более старые от этого должны
    сдвинуться на 1. Группа проектов (максимум пара сотен на всю платформу) —
    не каталог компании, где такой пересчёт на каждую вставку был бы дорогим
    (см. _refresh_company_feed_rank), поэтому здесь его можно позволить на
    каждую синхронизацию.
    """
    rows = await pool.fetch(_PROJECT_GROUP_FEED_SLOT_QUERY, created_by_admin, is_public)
    if not rows:
        return

    client = get_typesense_client()
    patches = [{"id": str(r["id"]), "feed_slot": r["feed_slot"]} for r in rows]
    for i in range(0, len(patches), _BATCH_SIZE):
        await asyncio.to_thread(
            client.collections["projects"].documents.import_,
            patches[i : i + _BATCH_SIZE],
            {"action": "update"},
        )


async def fetch_and_upsert_project(pool: asyncpg.Pool, project_id: int) -> None:
    """Получает полные данные проекта из БД и индексирует в Typesense."""
    try:
        row = await pool.fetchrow(_PROJECT_QUERY, project_id)
        if not row:
            logger.warning(f"Typesense: проект {project_id} не найден в БД, пропускаем")
            return
        row_dict = dict(row)
        doc = project_to_doc(row_dict)
        client = get_typesense_client()

        # Публичность могла смениться (специалиста разверифицировали, проект сняли
        # с публикации и т.п.) — тогда проект переходит в другую группу (created_by_admin,
        # is_public), а прежняя группа остаётся с дырой на месте его старого feed_slot,
        # если её не пересчитать отдельно. created_by_admin у проекта не меняется, поэтому
        # старую группу вычисляем по is_public прежнего документа.
        old_is_public: bool | None = None
        try:
            existing = await asyncio.to_thread(
                client.collections["projects"].documents[str(project_id)].retrieve
            )
            old_is_public = bool(existing.get("is_public", False))
        except ObjectNotFound:
            pass

        await asyncio.to_thread(
            client.collections["projects"].documents.upsert, doc
        )
        created_by_admin = row_dict["created_by_admin"]
        new_is_public = project_is_public(row_dict)
        await _refresh_project_group_feed_slot(pool, created_by_admin, new_is_public)
        if old_is_public is not None and old_is_public != new_is_public:
            await _refresh_project_group_feed_slot(pool, created_by_admin, old_is_public)
    except Exception as e:
        logger.warning(f"Typesense: ошибка синхронизации проекта {project_id}: {e}")


_SPECIALIST_PROJECT_IDS_QUERY = """
    SELECT id FROM mydb.projects
    WHERE specialist_id = $1 AND deleted_at IS NULL
"""


async def resync_specialist_projects(pool: asyncpg.Pool, specialist_id: int) -> None:
    """
    Повторно индексирует все проекты специалиста в Typesense.

    Вызывается при изменении specialists.is_verified, т.к. это поле влияет
    на is_public всех проектов специалиста.
    """
    try:
        rows = await pool.fetch(_SPECIALIST_PROJECT_IDS_QUERY, specialist_id)
        project_ids = [row["id"] for row in rows]
        if not project_ids:
            logger.info(f"Typesense: у специалиста {specialist_id} нет проектов для ресинхронизации")
            return

        logger.info(
            f"Typesense: ресинхронизация {len(project_ids)} проектов специалиста {specialist_id}"
        )
        for project_id in project_ids:
            await fetch_and_upsert_project(pool, project_id)
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка bulk-ресинхронизации проектов специалиста {specialist_id}: {e}"
        )


_PROJECT_IDS_BY_PRODUCTS_QUERY = """
    SELECT DISTINCT project_id
    FROM mydb.project_products
    WHERE product_id = ANY($1::int[])
"""

_PROJECT_IDS_BY_COMPANY_PRODUCTS_QUERY = """
    SELECT DISTINCT pp.project_id
    FROM mydb.project_products pp
    JOIN mydb.products pr ON pr.id = pp.product_id
    WHERE pr.company_id = $1
"""


async def project_ids_with_products(
    pool: asyncpg.Pool, product_ids: list[int]
) -> list[int]:
    """Проекты, в которых лежит любой из перечисленных товаров.

    Отдельно от ресинхронизации, потому что при ЖЁСТКОМ удалении товара спросить
    об этом можно только ДО удаления: строка связи уходит по каскаду вместе с
    товаром, и после удаления проект уже ничем с ним не связан.
    """
    if not product_ids:
        return []
    try:
        rows = await pool.fetch(_PROJECT_IDS_BY_PRODUCTS_QUERY, product_ids)
        return [row["project_id"] for row in rows]
    except Exception as e:
        logger.warning(f"Typesense: не удалось найти проекты товаров {product_ids}: {e}")
        return []


async def resync_projects(pool: asyncpg.Pool, project_ids: list[int]) -> None:
    """Переиндексирует перечисленные проекты: у них сменился состав видимых товаров.

    Число товаров в документе проекта считается по видимым товарам, а товар живёт
    своей жизнью: его удаляют в кабинете, мягко сносят импортом, снимают с
    публикации, а компанию лишают верификации. Без этого вызова документ проекта
    остаётся с прежним числом до следующей правки самого проекта или полного
    реиндекса.
    """
    if not project_ids:
        return
    logger.info(f"Typesense: ресинхронизация {len(project_ids)} проектов после смены товаров")
    for project_id in project_ids:
        await fetch_and_upsert_project(pool, project_id)


_PROJECT_IDS_BY_GROUPS_QUERY = """
    SELECT DISTINCT pp.project_id
    FROM mydb.project_products pp
    JOIN mydb.products pr ON pr.id = pp.product_id
    WHERE pr.group_id = ANY($1::int[])
"""


async def _resync_projects_of_products(pool: asyncpg.Pool, product_ids: list[int]) -> None:
    """Пересчитать документы проектов, в которых лежат эти товары.

    Зовётся в конце каждой синхронизации товаров: число товаров в документе
    проекта считается по видимым товарам (`utils/project_product_sql`), а
    видимость товара меняется вместе с его документом. Почти всегда проектов
    нет — один запрос по индексу `project_products(product_id)`. Ошибки
    глотаются: проект досчитается при следующей правке или реиндексе.
    """
    if not product_ids:
        return
    try:
        await resync_projects(pool, await project_ids_with_products(pool, product_ids))
    except Exception as e:
        logger.warning(f"Typesense: не пересчитаны проекты товаров {product_ids[:5]}…: {e}")


async def _resync_projects_of_groups(pool: asyncpg.Pool, group_ids: list[int]) -> None:
    """То же, что `_resync_projects_of_products`, по группам товаров."""
    if not group_ids:
        return
    try:
        rows = await pool.fetch(_PROJECT_IDS_BY_GROUPS_QUERY, group_ids)
        await resync_projects(pool, [row["project_id"] for row in rows])
    except Exception as e:
        logger.warning(f"Typesense: не пересчитаны проекты групп {group_ids[:5]}…: {e}")


async def resync_projects_with_company_products(
    pool: asyncpg.Pool, company_id: int
) -> None:
    """Переиндексирует проекты, где есть товары компании: их состав менял импорт.

    Импорт и сносит (`delete_missing_products`), и воскрешает (`deleted_at = NULL`
    в bulk-обновлении) товары пачками, поэтому здесь берутся все проекты с
    товарами компании, а не список удалённых: список не покрыл бы воскрешение.
    Проектов с чужими товарами единицы, полный обход тут дешевле, чем
    ресинхронизация каталога рядом.
    """
    try:
        rows = await pool.fetch(_PROJECT_IDS_BY_COMPANY_PRODUCTS_QUERY, company_id)
        await resync_projects(pool, [row["project_id"] for row in rows])
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка ресинхронизации проектов с товарами компании {company_id}: {e}"
        )


async def delete_all_specialist_projects(pool: asyncpg.Pool, specialist_id: int) -> None:
    """Удаляет все проекты специалиста из Typesense (при удалении аккаунта)."""
    try:
        rows = await pool.fetch(_SPECIALIST_PROJECT_IDS_QUERY, specialist_id)
        project_ids = [row["id"] for row in rows]
        if not project_ids:
            return
        logger.info(
            f"Typesense: удаление {len(project_ids)} проектов специалиста {specialist_id}"
        )
        for project_id in project_ids:
            await delete_project(pool, project_id)
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка удаления проектов специалиста {specialist_id}: {e}"
        )


async def delete_project(pool: asyncpg.Pool, project_id: int) -> None:
    """
    Удаляет документ проекта из Typesense.

    Проект, исчезая из своей группы (created_by_admin, is_public), оставляет дыру
    на месте своего feed_slot — без пересчёта оставшиеся в группе так и остаются
    сдвинутыми, будто удалённый проект всё ещё там. is_public/created_by_admin
    берутся из документа перед удалением, а не из БД: строка к этому моменту уже
    может быть мягко удалена или недоступна вызывающему.
    """
    client = get_typesense_client()
    old_created_by_admin: bool | None = None
    old_is_public: bool | None = None
    try:
        existing = await asyncio.to_thread(
            client.collections["projects"].documents[str(project_id)].retrieve
        )
        old_created_by_admin = bool(existing.get("created_by_admin", False))
        old_is_public = bool(existing.get("is_public", False))
    except ObjectNotFound:
        pass

    try:
        await asyncio.to_thread(
            client.collections["projects"].documents[str(project_id)].delete
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка удаления проекта {project_id}: {e}")
        return

    if old_is_public is not None:
        await _refresh_project_group_feed_slot(pool, old_created_by_admin, old_is_public)


# ─── Articles ─────────────────────────────────────────────────────────────────

_ARTICLE_QUERY = """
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
    LEFT JOIN mydb.users u ON u.id = s.user_id
    WHERE a.id = $1
      AND a.deleted_at IS NULL
      AND (s.id IS NULL OR u.deleted_at IS NULL)
"""


async def fetch_and_upsert_article(pool: asyncpg.Pool, article_id: int) -> None:
    """Получает полные данные статьи из БД и индексирует в Typesense."""
    try:
        row = await pool.fetchrow(_ARTICLE_QUERY, article_id)
        if not row:
            logger.warning(f"Typesense: статья {article_id} не найдена в БД, пропускаем")
            return
        doc = article_to_doc(dict(row))
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["articles"].documents.upsert, doc
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка синхронизации статьи {article_id}: {e}")


_SPECIALIST_ARTICLE_IDS_QUERY = """
    SELECT id FROM mydb.articles
    WHERE specialist_id = $1 AND deleted_at IS NULL
"""


async def resync_specialist_articles(pool: asyncpg.Pool, specialist_id: int) -> None:
    """
    Повторно индексирует все статьи специалиста.

    Вызывается при изменении specialists.is_verified/is_published — эти поля
    входят в is_public каждой статьи автора.
    """
    try:
        rows = await pool.fetch(_SPECIALIST_ARTICLE_IDS_QUERY, specialist_id)
        article_ids = [row["id"] for row in rows]
        if not article_ids:
            return
        logger.info(
            f"Typesense: ресинхронизация {len(article_ids)} статей специалиста {specialist_id}"
        )
        for article_id in article_ids:
            await fetch_and_upsert_article(pool, article_id)
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка bulk-ресинхронизации статей специалиста {specialist_id}: {e}"
        )


async def delete_all_specialist_articles(pool: asyncpg.Pool, specialist_id: int) -> None:
    """Удаляет все статьи специалиста из Typesense (при удалении аккаунта)."""
    try:
        rows = await pool.fetch(_SPECIALIST_ARTICLE_IDS_QUERY, specialist_id)
        article_ids = [row["id"] for row in rows]
        if not article_ids:
            return
        logger.info(
            f"Typesense: удаление {len(article_ids)} статей специалиста {specialist_id}"
        )
        for article_id in article_ids:
            await delete_article(article_id)
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка удаления статей специалиста {specialist_id}: {e}"
        )


async def delete_article(article_id: int) -> None:
    """Удаляет документ статьи из Typesense."""
    try:
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["articles"].documents[str(article_id)].delete
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка удаления статьи {article_id}: {e}")


# ─── Catalog (категории и комнаты) ────────────────────────────────────────────

async def upsert_catalog_item(doc: dict) -> None:
    """Upsert категории или комнаты в коллекцию catalog."""
    try:
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["catalog"].documents.upsert, doc
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка upsert catalog {doc.get('id')}: {e}")


async def delete_catalog_item(doc_id: str) -> None:
    """Удаляет документ из catalog ('cat_38' или 'room_1')."""
    try:
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["catalog"].documents[doc_id].delete
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка удаления catalog {doc_id}: {e}")


# ─── Companies ────────────────────────────────────────────────────────────────

# Услуги компании одной строкой для services_text: название, описание и пункты
# «что входит» через перевод строки, в порядке показа — чтобы по «замер окон»
# находилась компания. Общий фрагмент для sync и reindex — две копии
# разошлись бы на первой же правке набора полей.
_COMPANY_SERVICES_TEXT_SQL = """
    (
        SELECT string_agg(
            concat_ws(
                E'\\n', s.name, s.description,
                NULLIF(array_to_string(s.included, E'\\n'), '')
            ),
            E'\\n' ORDER BY s.position, s.id
        )
        FROM mydb.company_services s
        WHERE s.company_id = c.id AND s.is_published
    ) AS services_text
"""

_COMPANY_QUERY = f"""
    SELECT
        c.id, c.name, c.description, c.logo_thumbnail,
        c.is_published, c.is_verified, c.is_nationwide, c.priority_rank, c.created_at,
        COALESCE(
            array_agg(DISTINCT cc.city_id) FILTER (WHERE cc.city_id IS NOT NULL),
            ARRAY[]::int[]
        ) AS city_ids,
        {_COMPANY_SERVICES_TEXT_SQL}
    FROM mydb.companies c
    JOIN mydb.users u ON u.id = c.user_id
    LEFT JOIN mydb.city_company cc ON cc.company_id = c.id
    WHERE c.id = $1
      AND u.deleted_at IS NULL
    GROUP BY c.id
"""

_COMPANY_PRODUCT_IDS_QUERY = """
    SELECT p.id
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    WHERE pg.company_id = $1
    ORDER BY p.id
"""


async def fetch_and_upsert_company(pool: asyncpg.Pool, company_id: int) -> None:
    """Получает полные данные компании из БД и индексирует в Typesense."""
    try:
        row = await pool.fetchrow(_COMPANY_QUERY, company_id)
        if not row:
            logger.warning(f"Typesense: компания {company_id} не найдена в БД, пропускаем")
            return
        doc = company_to_doc(dict(row))
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["companies"].documents.upsert, doc
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка синхронизации компании {company_id}: {e}")


async def delete_all_company_products(pool: asyncpg.Pool, company_id: int) -> None:
    """Удаляет все товары компании из Typesense (при удалении аккаунта)."""
    try:
        rows = await pool.fetch(_COMPANY_PRODUCT_IDS_QUERY, company_id)
        product_ids = [row["id"] for row in rows]
        if not product_ids:
            return
        logger.info(
            f"Typesense: удаление {len(product_ids)} товаров компании {company_id}"
        )
        for product_id in product_ids:
            await delete_product(product_id)
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка удаления товаров компании {company_id}: {e}"
        )
    await resync_projects_with_company_products(pool, company_id)


async def delete_company(company_id: int) -> None:
    """Удаляет документ компании из Typesense."""
    try:
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["companies"].documents[str(company_id)].delete
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка удаления компании {company_id}: {e}")


# ─── Video posts ──────────────────────────────────────────────────────────────

# Общие для инкрементального sync и полного реиндекса (app/typesense/reindex.py,
# reindex_video_posts) — набор колонок вынесен в константу, чтобы поля документа
# не разъезжались между двумя путями индексации. Реиндекс добавляет собственный
# WHERE (без id = $1) поверх той же выборки полей.
_VIDEO_POST_FIELDS_SQL = """
    v.id, v.author_type, v.author_id, v.title, v.description, v.status,
    v.is_verified, v.is_active, v.duration_seconds, v.poster_url,
    v.width, v.height, v.progress_percent, v.error_message, v.created_at,
    c.name AS company_name,
    c.logo_thumbnail AS company_logo_thumbnail,
    c.logo AS company_logo,
    CASE WHEN s.is_published THEN s.full_name END AS specialist_name,
    CASE WHEN s.is_published THEN s.avatar_thumbnail END AS specialist_avatar_thumbnail,
    CASE WHEN s.is_published THEN s.avatar END AS specialist_avatar
"""

# Автор полиморфный (компания/специалист/админ), поэтому два LEFT JOIN, каждый
# со своим author_type в условии: без него id из одной таблицы совпал бы с id из
# другой и подписал ролик чужим именем. Джойны — часть общей константы, чтобы
# реиндекс не собирал документ по другой выборке, чем инкрементальный sync.
_VIDEO_POST_FROM_SQL = """
    FROM mydb.video_posts v
    LEFT JOIN mydb.companies c
           ON v.author_type = 'company' AND c.id = v.author_id
    LEFT JOIN mydb.specialists s
           ON v.author_type = 'specialist' AND s.id = v.author_id
          AND s.deleted_at IS NULL
    LEFT JOIN mydb.users uc ON uc.id = c.user_id
    LEFT JOIN mydb.users us ON us.id = s.user_id
"""

# Ролик удалённого автора вне выдачи — то же правило, что у товаров и профилей.
# Аккаунт удаляют раз, а документы роликов пересобираются при каждом обновлении
# статуса транскодинга, так что без этого условия ленту вернул бы первый же
# heartbeat. Админский ролик автора не имеет вовсе (обе стороны NULL) и условие
# проходит.
_VIDEO_POST_AUTHOR_ALIVE_SQL = """
      AND (c.id IS NULL OR uc.deleted_at IS NULL)
      AND (s.id IS NULL OR us.deleted_at IS NULL)
"""

_VIDEO_POST_QUERY = f"""
    SELECT {_VIDEO_POST_FIELDS_SQL}
    {_VIDEO_POST_FROM_SQL}
    WHERE v.id = $1 AND v.deleted_at IS NULL
{_VIDEO_POST_AUTHOR_ALIVE_SQL}"""


def resolve_video_author(row: dict) -> tuple[str, str]:
    """Имя и аватар автора ролика: (author_name, author_avatar_url).

    Миниатюра в приоритете перед полноразмерным файлом — в ленте аватар
    рисуется в сорок пикселей, тянуть ради него логотип на 2000px незачем.

    Автор админского ролика — сама площадка (VIDEO_POST_ADMIN_AUTHOR_NAME):
    личность администратора наружу не показывается, и строки с названием у него
    всё равно нет. Пустая строка вместо None — Typesense не примет null в
    string-поле, а клиент отличает «нет автора» по пустоте.
    """
    author_type = row.get("author_type")
    if author_type == "company":
        return (
            row.get("company_name") or "",
            row.get("company_logo_thumbnail") or row.get("company_logo") or "",
        )
    if author_type == "specialist":
        return (
            row.get("specialist_name") or "",
            row.get("specialist_avatar_thumbnail") or row.get("specialist_avatar") or "",
        )
    return (
        settings.VIDEO_POST_ADMIN_AUTHOR_NAME,
        settings.VIDEO_POST_ADMIN_AUTHOR_AVATAR_URL or "",
    )


def video_post_to_doc(row: dict) -> dict:
    """Преобразует видео-пост в документ коллекции video_posts.

    Кроме публичных полей документ несёт состояние кабинета автора — status,
    is_verified/is_active, progress_percent, error_message. Ни списочной ручки,
    ни детальной в API нет (см. app/routers/video_posts.py), поэтому Typesense —
    единственный источник и для ленты, и для экрана «мои видео», и всё, что
    рисует карточку, обязано лежать здесь. Публичный ключ такие документы всё
    равно не видит: он фильтрует по is_public, а тот у неготового видео false.

    Имя и аватар автора здесь денормализованы по той же причине — взять их
    приложению больше неоткуда, а отдельный запрос за автором встал бы роунд-
    трипом перед отрисовкой ленты. Плата за это — инвалидация: переименование
    компании или смена логотипа обязаны дёрнуть resync_author_video_posts,
    иначе карточка будет подписана старым именем до следующего реиндекса.

    share_code/share_url считаются из id, а не хранятся: кодек в
    app/utils/short_code.py — чистая биекция без состояния. Лежат в документе
    по той же причине, по которой здесь лежит всё остальное, — детальной ручки,
    из которой их можно было бы взять, у видео нет. Формула серверная, и
    собрать ссылку на клиенте нельзя; обратный резолв «код → карточка» идёт
    фильтром по share_code, поэтому оно индексируемое, в отличие от share_url.
    """
    share_code = encode_id(row["id"])
    author_name, author_avatar_url = resolve_video_author(row)
    return {
        "id": str(row["id"]),
        "title": row.get("title") or "",
        "description": row.get("description") or "",
        "author_type": row["author_type"],
        "author_id": row["author_id"],
        "author_name": author_name,
        "author_avatar_url": author_avatar_url,
        "duration_seconds": row.get("duration_seconds"),
        "poster_url": row.get("poster_url") or "",
        # Размеры выходного рендишна. Пусто у роликов до миграции 152 и у всего,
        # что ещё не доехало до ready, — карточка обязана это переживать.
        "width": row.get("width"),
        "height": row.get("height"),
        "share_code": share_code or "",
        "share_url": build_share_url("video", row["id"]) or "",
        "is_public": video_post_is_public(row),
        "status": row["status"],
        "is_verified": bool(row["is_verified"]),
        "is_active": bool(row["is_active"]),
        "progress_percent": row.get("progress_percent"),
        "error_message": row.get("error_message") or "",
        "created_at": int(row["created_at"].timestamp()),
    }


async def fetch_and_upsert_video_post(pool: asyncpg.Pool, video_post_id: int) -> None:
    """Получает данные видео-поста из БД и индексирует в Typesense."""
    try:
        row = await pool.fetchrow(_VIDEO_POST_QUERY, video_post_id)
        if not row:
            logger.warning(f"Typesense: видео-пост {video_post_id} не найден в БД, пропускаем")
            return
        doc = video_post_to_doc(dict(row))
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["video_posts"].documents.upsert, doc
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка синхронизации видео-поста {video_post_id}: {e}")


_VIDEO_AUTHOR_QUERIES = {
    "company": """
        SELECT 'company' AS author_type,
               name           AS company_name,
               logo_thumbnail AS company_logo_thumbnail,
               logo           AS company_logo
        FROM mydb.companies
        WHERE id = $1
    """,
    "specialist": """
        SELECT 'specialist' AS author_type,
               CASE WHEN is_published THEN full_name END AS specialist_name,
               CASE WHEN is_published THEN avatar_thumbnail END AS specialist_avatar_thumbnail,
               CASE WHEN is_published THEN avatar END AS specialist_avatar
        FROM mydb.specialists
        WHERE id = $1 AND deleted_at IS NULL
    """,
}


async def resync_author_video_posts(
    pool: asyncpg.Pool, author_type: str, author_id: int
) -> None:
    """Обновляет подпись автора во всех его роликах после правки профиля.

    Одним PATCH по filter_by, а не перебором документов: имя и аватар у всех
    роликов одного автора одинаковые, поэтому читать их id из БД незачем.

    Именно частичное обновление, а не пересборка документа: у ролика в работе
    прямо сейчас пишется progress_percent из heartbeat, и полный upsert из БД
    мог бы вернуть прогресс назад. По той же причине это не delete+import, как
    в resync_company_products, — там между удалением и заливкой в ленте
    образуется дыра.

    Админские ролики не ресинкаются: их подпись — константа из конфига.
    """
    query = _VIDEO_AUTHOR_QUERIES.get(author_type)
    if query is None:
        return
    try:
        row = await pool.fetchrow(query, author_id)
        if row is None:
            logger.warning(
                f"Typesense: автор {author_type}:{author_id} не найден, "
                "подпись роликов не обновлена"
            )
            return

        author_name, author_avatar_url = resolve_video_author(dict(row))
        client = get_typesense_client()
        result = await asyncio.to_thread(
            client.collections["video_posts"].documents.update,
            {"author_name": author_name, "author_avatar_url": author_avatar_url},
            {"filter_by": f"author_type:={author_type} && author_id:={author_id}"},
        )
        logger.info(
            f"Typesense: подпись автора {author_type}:{author_id} обновлена в "
            f"{result.get('num_updated', 0)} видео"
        )
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка обновления подписи автора {author_type}:{author_id}: {e}"
        )


_AUTHOR_VIDEO_POST_IDS_QUERY = """
    SELECT id FROM mydb.video_posts
    WHERE author_type = $1 AND author_id = $2 AND deleted_at IS NULL
    ORDER BY id
"""


async def reindex_author_video_posts(
    pool: asyncpg.Pool, author_type: str, author_id: int
) -> None:
    """Заново собирает документы всех роликов автора (после восстановления аккаунта).

    Не `resync_author_video_posts`: та патчит подпись в существующих
    документах, а после удаления аккаунта документов нет вовсе — их нужно
    собрать из БД целиком.
    """
    try:
        rows = await pool.fetch(_AUTHOR_VIDEO_POST_IDS_QUERY, author_type, author_id)
        if not rows:
            return
        logger.info(
            f"Typesense: реиндексация {len(rows)} видео автора {author_type}:{author_id}"
        )
        for row in rows:
            await fetch_and_upsert_video_post(pool, row["id"])
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка реиндексации видео автора {author_type}:{author_id}: {e}"
        )


async def delete_all_author_video_posts(author_type: str, author_id: int) -> None:
    """Удаляет все ролики автора из Typesense (при удалении аккаунта).

    Одним filter_by, а не перебором id: список роликов автора в БД остаётся,
    но в индексе их быть не должно, и читать их id ради этого незачем.
    """
    if author_type not in ("company", "specialist"):
        return
    try:
        client = get_typesense_client()
        result = await asyncio.to_thread(
            client.collections["video_posts"].documents.delete,
            {"filter_by": f"author_type:={author_type} && author_id:={author_id}"},
        )
        logger.info(
            f"Typesense: удалено {result.get('num_deleted', 0)} видео автора "
            f"{author_type}:{author_id}"
        )
    except Exception as e:
        logger.warning(
            f"Typesense: ошибка удаления видео автора {author_type}:{author_id}: {e}"
        )


async def delete_video_post(video_post_id: int) -> None:
    """Удаляет документ видео-поста из Typesense."""
    try:
        client = get_typesense_client()
        await asyncio.to_thread(
            client.collections["video_posts"].documents[str(video_post_id)].delete
        )
    except Exception as e:
        logger.warning(f"Typesense: ошибка удаления видео-поста {video_post_id}: {e}")

