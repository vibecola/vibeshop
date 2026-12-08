from __future__ import annotations

import json
from typing import TYPE_CHECKING

import asyncpg

from app.embed_enqueue import enqueue_embed_job
from app.exceptions import ProductExists
from app.models import (
    ProductCreate,
    ProductImageCreate,
    ProductUpdate,
)
from app.repositories.attribute_mappings import lock_for_value_writes
from app.repositories.filter_layer_settings import layer_enabled
from app.utils.logging import get_logger

if TYPE_CHECKING:
    from app.models import ImportProductItem

logger = get_logger("repositories.products")

# varchar(100): хвост с id не обрезается, иначе два надгробия могли бы совпасть. Повторный вызов
# ничего не дописывает. Штамп свой, а не COALESCE: восстановление аккаунта снимает только штамп
# аккаунта и вернуло бы живым товар, удалённый человеком. См. ProductRepository.delete.
_SOFT_DELETE_WITH_TOMBSTONE_SQL = """
    UPDATE mydb.products
    SET deleted_at = now(),
        sku = CASE
            WHEN sku IS NULL OR sku LIKE '%#deleted-' || id THEN sku
            ELSE left(sku, 100 - length('#deleted-' || id)) || '#deleted-' || id
        END
    WHERE id = $1
"""


def _attribute_pairs(raw) -> dict[tuple[str, str], int]:
    """``{(имя, значение) в нижнем регистре: id значения}`` из json_agg."""
    items = json.loads(raw) if isinstance(raw, str) else (raw or [])
    return {(name, value): value_id for name, value, value_id in items}


# Значение характеристики ищется и заводится по ключу mydb.attr_value_key:
# «дерево», «Дерево» и « ДЕРЕВО » — одна строка справочника (миграция 182, там
# же уникальный индекс). Сравнивает база, а не Python: lower() у них расходится
# на краях, и правило «одно ли это значение» должно быть одно.

# Соответствие всему сырому значению («Краасный» → Красный, «Любой» → не
# значение). Мёртвые id канона отбрасываются; если не осталось ни одного —
# ids NULL, и значение разбирается дальше, как без соответствия.
_WHOLE_MAPPING_SQL = """
    SELECT t.aid, t.raw, m.action,
           CASE WHEN m.action = 'map' THEN (
                    SELECT array_agg(v.id ORDER BY x.o)
                      FROM unnest(m.canonical_value_ids) WITH ORDINALITY AS x(id, o)
                      JOIN mydb.attribute_values v ON v.id = x.id)
                ELSE '{}'::int[]
           END AS ids
      FROM unnest($1::int[], $2::text[]) AS t(aid, raw)
      JOIN mydb.attribute_value_mappings m
        ON m.attribute_id = t.aid
       AND m.raw_key = mydb.attr_value_key(t.raw)
       AND m.action IN ('map', 'not_value')
       AND NOT m.layer_only
"""

# Части значения. «;» режет всегда, «/» — только у цвета: у «Типа комнаты»
# «Столовая/кухня» — одно значение. У значения без разделителей часть одна.
# Каждая часть — через соответствие, иначе канон по ключу; ids NULL — часть
# не разрешилась.
_PARTS_SQL = """
    WITH t AS (
        SELECT DISTINCT aid, raw FROM unnest($1::int[], $2::text[]) AS t(aid, raw)
    ), parts AS (
        SELECT t.aid, t.raw, p.part, p.ord
          FROM t
          JOIN mydb.attributes a ON a.id = t.aid
          CROSS JOIN LATERAL regexp_split_to_table(
                t.raw, CASE WHEN a.value_type = 'color' THEN '[;/]' ELSE ';' END
          ) WITH ORDINALITY AS p(part, ord)
         WHERE btrim(p.part) <> ''
    )
    SELECT parts.aid, parts.raw, parts.ord,
           CASE
             WHEN m.action = 'map' THEN (
                 SELECT array_agg(v.id ORDER BY x.o)
                   FROM unnest(m.canonical_value_ids) WITH ORDINALITY AS x(id, o)
                   JOIN mydb.attribute_values v ON v.id = x.id)
             WHEN m.action = 'not_value' THEN '{}'::int[]
             ELSE (
                 SELECT array_agg(c.id)
                   FROM mydb.attribute_values c
                  WHERE c.attribute_id = parts.aid
                    AND c.is_canonical
                    AND mydb.attr_value_key(c.display_value) = mydb.attr_value_key(parts.part))
           END AS ids
      FROM parts
      LEFT JOIN mydb.attribute_value_mappings m
             ON m.attribute_id = parts.aid
            AND m.raw_key = mydb.attr_value_key(parts.part)
            AND m.action IN ('map', 'not_value')
            AND NOT m.layer_only
     ORDER BY parts.aid, parts.raw, parts.ord
"""


def _merge_ids(lists) -> list[int]:
    out: list[int] = []
    for ids in lists:
        for vid in ids:
            if vid not in out:
                out.append(vid)
    return out


async def _resolve_value_ids(
    conn: asyncpg.Connection, pairs: list[tuple[int, str]]
) -> dict[tuple[int, str], list[int]]:
    """(id характеристики, сырое значение) → id значений, которые встанут у товара.

    Порядок (NEC-591): соответствие всему значению → каждая часть набора через
    соответствие или канон → сырое как есть (найти по ключу или завести).
    Пустой список — «не значение»: у товара его не будет. Соответствия с
    `skip` не читаются: до решения человека значение пишется как пришло.

    Общий для кабинета и импорта, чтобы правило «во что превращается
    написание» было одно.
    """
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return {}
    # Решение по значению ждёт, пока эта транзакция допишет связи
    # (attribute_mappings.VALUE_WRITES_LOCK).
    await lock_for_value_writes(conn)
    aids = [p[0] for p in pairs]
    raws = [p[1] for p in pairs]

    out: dict[tuple[int, str], list[int]] = {}
    # Слой фильтров включён (NEC-634): значение пишется как прислал поставщик,
    # сводит его только слой — карточка остаётся словами производителя.
    resolve = not await layer_enabled(conn)
    for r in (await conn.fetch(_WHOLE_MAPPING_SQL, aids, raws)) if resolve else []:
        if r["ids"] is not None:
            out[(r["aid"], r["raw"])] = list(r["ids"])

    rest = [p for p in pairs if p not in out] if resolve else []
    if rest:
        parts: dict[tuple[int, str], list] = {}
        for r in await conn.fetch(_PARTS_SQL, [p[0] for p in rest], [p[1] for p in rest]):
            parts.setdefault((r["aid"], r["raw"]), []).append(r["ids"])
        for key, lists in parts.items():
            if all(ids is not None for ids in lists):
                out[key] = _merge_ids(lists)

    missing = [p for p in pairs if p not in out]
    if missing:
        # Как до соответствий: найти по ключу или завести сырое. Разные
        # написания одного значения в одном пакете — одна строка, а ON
        # CONFLICT закрывает гонку с параллельной записью.
        await conn.execute(
            """
            INSERT INTO mydb.attribute_values (attribute_id, display_value, numeric_value)
            SELECT DISTINCT ON (t.aid, mydb.attr_value_key(t.raw))
                   t.aid, mydb.attr_value_clean(t.raw),
                   -- У числовой характеристики число пишется числом (NEC-590).
                   CASE WHEN a.value_type = 'number' THEN mydb.attr_numeric(t.raw) END
              FROM unnest($1::int[], $2::text[]) AS t(aid, raw)
              JOIN mydb.attributes a ON a.id = t.aid
             ORDER BY t.aid, mydb.attr_value_key(t.raw), t.raw
            ON CONFLICT DO NOTHING
            """,
            [m[0] for m in missing], [m[1] for m in missing],
        )
        for r in await conn.fetch(
            """
            SELECT DISTINCT ON (t.aid, t.raw) t.aid, t.raw, av.id
              FROM unnest($1::int[], $2::text[]) AS t(aid, raw)
              JOIN mydb.attribute_values av
                ON av.attribute_id = t.aid
               AND mydb.attr_value_key(av.display_value) = mydb.attr_value_key(t.raw)
             ORDER BY t.aid, t.raw, av.id
            """,
            [m[0] for m in missing], [m[1] for m in missing],
        ):
            out[(r["aid"], r["raw"])] = [r["id"]]
    return out


# Имя характеристики ищется и заводится по тому же ключу, что и значение
# (миграция 197, уникальный индекс по mydb.attr_value_key(name)): «Мощность, вт»
# при заведённой «Мощность, Вт» — та же характеристика, а не двойник.
_ATTRIBUTE_IDS_SQL = """
    SELECT n AS name, a.id
      FROM unnest($1::text[]) AS n
      JOIN mydb.attributes a ON mydb.attr_value_key(a.name) = mydb.attr_value_key(n)
"""

# Соответствие имени поставщика нашей характеристике (NEC-590) и значение в её
# единице. `value` NULL — под нашу характеристику значение не идёт: множитель не
# 1, а значение не число («45-60» из «Ширина (см)»). У числовой характеристики
# и при множителе 1 число приводится к одному виду («45,0» → «45»); у прочих
# значение не трогается.
_NAME_MAPPING_SQL = """
    SELECT t.name, t.raw, m.attribute_id AS target,
           CASE WHEN a.value_type = 'number' OR m.factor <> 1
                THEN coalesce(mydb.attr_convert_value(t.raw, m.factor, m.source_unit),
                              CASE WHEN m.factor = 1 THEN t.raw END)
                ELSE t.raw
           END AS value
      FROM unnest($1::text[], $2::text[]) AS t(name, raw)
      JOIN mydb.attribute_name_mappings m
        ON m.raw_key = mydb.attr_value_key(t.name) AND m.action = 'map' AND NOT m.layer_only
      JOIN mydb.attributes a ON a.id = m.attribute_id
"""


async def _attribute_ids_by_names(conn: asyncpg.Connection, names: list[str]) -> dict[str, int]:
    """Имя → id характеристики с этим именем: найти по ключу или завести."""
    names = list(dict.fromkeys(names))
    if not names:
        return {}
    # NOT EXISTS — чтобы имя, которое уже есть, не тратило номер из
    # последовательности на каждом пакете; ON CONFLICT закрывает гонку.
    await conn.execute(
        """
        INSERT INTO mydb.attributes (name, value_type)
        SELECT DISTINCT ON (mydb.attr_value_key(n)) mydb.attr_value_clean(n), 'text'
          FROM unnest($1::text[]) AS n
         WHERE NOT EXISTS (SELECT 1 FROM mydb.attributes a
                            WHERE mydb.attr_value_key(a.name) = mydb.attr_value_key(n))
         ORDER BY mydb.attr_value_key(n), n
        ON CONFLICT DO NOTHING
        """,
        names,
    )
    return {r["name"]: r["id"] for r in await conn.fetch(_ATTRIBUTE_IDS_SQL, names)}


async def _resolve_names(
    conn: asyncpg.Connection, pairs: list[tuple[str, str]]
) -> dict[tuple[str, str], tuple[int, str]]:
    """(имя из фида или кабинета, сырое значение) → (id характеристики, значение).

    Раньше значения разрешается имя (NEC-590): «Ширина (см)» = 45 при
    соответствии на нашу «Ширину» в миллиметрах — это (Ширина, «450»). Без
    соответствия имя ищется по ключу или заводится, значение остаётся как
    пришло. Общий для кабинета и импорта, как `_resolve_value_ids`.
    """
    pairs = list(dict.fromkeys(pairs))
    if not pairs:
        return {}
    # Решение об имени удаляет характеристику поставщика: оно ждёт, пока эта
    # транзакция допишет, тем же замком, что и решение о значении.
    await lock_for_value_writes(conn)

    out: dict[tuple[str, str], tuple[int, str]] = {}
    # Слой фильтров включён (NEC-634): имя остаётся именем поставщика.
    mapped = [] if await layer_enabled(conn) else await conn.fetch(
        _NAME_MAPPING_SQL, [p[0] for p in pairs], [p[1] for p in pairs]
    )
    for r in mapped:
        if r["value"] is not None:
            out[(r["name"], r["raw"])] = (r["target"], r["value"])

    rest = [p for p in pairs if p not in out]
    if rest:
        ids = await _attribute_ids_by_names(conn, [name for name, _ in rest])
        for name, raw in rest:
            out[(name, raw)] = (ids[name], raw)
    return out


async def _replace_import_attributes(
    conn: asyncpg.Connection,
    product_ids: list[int],
    attr_rows: list[tuple[int, int, int]],
) -> None:
    """Заменить у товаров набор, пришедший из фида (NEC-591).

    Стирается только своё — `source = 'import'`. То, что дописала нейронка
    (`enrichment`, например мощность из описания), фид не видит и не трогает:
    иначе первый же изменённый импорт съедал бы её работу. Если фид прислал
    значение, которое у товара уже стоит как дописанное, связь остаётся одна и
    становится значением фида: фид его подтвердил, а оставь её `enrichment` —
    сравнение с фидом (`fetch_import_state` читает только `import`) видело бы
    изменение на каждом прогоне.

    attr_rows: (product_id, attribute_value_id, sort_order).
    """
    if product_ids:
        await conn.execute(
            "DELETE FROM mydb.product_attributes WHERE product_id = ANY($1::int[]) AND source = 'import'",
            product_ids,
        )
    if attr_rows:
        await conn.execute(
            """
            INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order)
            SELECT * FROM unnest($1::int[], $2::int[], $3::int[])
            ON CONFLICT (product_id, attribute_value_id) DO UPDATE
               SET source = 'import', sort_order = EXCLUDED.sort_order
            """,
            [r[0] for r in attr_rows],
            [r[1] for r in attr_rows],
            [r[2] for r in attr_rows],
        )


async def _replace_own_attributes(
    conn: asyncpg.Connection, product_id: int, attr_value_ids: list[int]
) -> None:
    """Сохранить набор, который человек видит и правит в карточке.

    Форма показывает все значения товара, дописанные нейронкой тоже, поэтому
    убирается то, чего в присланном наборе нет, а оставшееся сохраняет свой
    источник: мощность, которую человек не тронул, не превращается в «из фида»
    и следующим импортом не стирается.
    """
    await conn.execute(
        "DELETE FROM mydb.product_attributes WHERE product_id = $1 AND attribute_value_id <> ALL($2::int[])",
        product_id, attr_value_ids,
    )
    if attr_value_ids:
        await conn.execute(
            """
            INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order)
            SELECT $1, av_id, rn - 1
              FROM unnest($2::int[]) WITH ORDINALITY AS t(av_id, rn)
            ON CONFLICT (product_id, attribute_value_id) DO UPDATE SET sort_order = EXCLUDED.sort_order
            """,
            product_id, attr_value_ids,
        )


class ProductRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ==================== Products ====================

    # --- Create ---
    async def create(self, item: ProductCreate) -> int:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                attr_value_ids = await self._resolve_attributes(conn, item.attributes or {})

                sku = item.sku or None  # пустая строка → NULL

                query = """
                    INSERT INTO mydb.products
                        (group_id, name, sku, price, description, is_published,
                         is_custom, discount_percent, old_price, unit, quantity,
                         brand, about_product, equipment, warranty, extra_info)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16)
                    RETURNING id
                """
                try:
                    item_id = await conn.fetchval(
                        query, item.product_group_id, item.name, sku, item.price,
                        item.description, item.is_published, item.is_custom,
                        item.discount_percent, item.old_price, item.unit,
                        item.quantity, item.brand, item.about_product,
                        item.equipment, item.warranty, item.extra_info,
                    )
                except asyncpg.UniqueViolationError as e:
                    if 'sku' in str(e):
                        raise ProductExists(f"SKU '{sku}' уже используется в вашей компании")
                    raise ProductExists("Товар с такими параметрами уже существует")

                if attr_value_ids:
                    await conn.execute("""
                        INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order)
                        SELECT $1, av_id, rn - 1
                        FROM unnest($2::int[]) WITH ORDINALITY AS t(av_id, rn)
                    """, item_id, attr_value_ids)

                return item_id

    # --- Read ---
    async def get_by_product_group(self, product_group_id: int) -> list[asyncpg.Record]:
        query = """
            SELECT p.*, pi.thumbnail_url,
                COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'attr_name', a.name,
                            'render_type', CASE WHEN a.value_type = 'color'
                                                THEN 'color' ELSE 'button' END,
                            'attr_value', av.display_value,
                            'color_hex', av.color_hex,
                            'base_color', cp.name,
                            'base_color_hex', cp.hex_code)
                        ORDER BY a.name
                    ) FILTER (WHERE a.id IS NOT NULL),
                    '[]'::jsonb
                ) AS variation_attrs
            FROM mydb.products p
            LEFT JOIN LATERAL (
                SELECT thumbnail_url
                FROM mydb.product_images
                WHERE product_id = p.id
                ORDER BY sort_order ASC, id ASC
                LIMIT 1
            ) pi ON true
            LEFT JOIN mydb.productgroup_variation_attributes pgva
                ON pgva.productgroup_id = p.group_id
            LEFT JOIN mydb.attribute_values av_axis
                ON av_axis.attribute_id = pgva.attribute_id
            LEFT JOIN mydb.product_attributes pa
                ON pa.product_id = p.id AND pa.attribute_value_id = av_axis.id
            LEFT JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
            LEFT JOIN mydb.attributes a ON a.id = av.attribute_id
            LEFT JOIN mydb.color_palette cp ON cp.id = av.base_color_id
            WHERE p.group_id = $1
              AND p.deleted_at IS NULL
            GROUP BY p.id, pi.thumbnail_url
            ORDER BY p.id
        """
        return await self.pool.fetch(query, product_group_id)

    async def get_by_id(self, item_id: int) -> asyncpg.Record | None:
        query = """
            SELECT p.*, pg.category_id, pg.company_id,
                   c.is_verified AS company_is_verified,
                   (SELECT u.deleted_at FROM mydb.users u WHERE u.id = c.user_id)
                       AS company_user_deleted_at,
                   c.name AS company_name,
                   c.about AS company_about,
                   c.logo AS company_logo,
                   c.logo_thumbnail AS company_logo_thumbnail,
                   (
                       SELECT b.address
                       FROM mydb.company_branches b
                       WHERE b.company_id = c.id
                       ORDER BY b.id
                       LIMIT 1
                   ) AS company_address,
                   (
                       SELECT COALESCE(
                           jsonb_agg(jsonb_build_object(
                               'id', cc.id, 'name', cc.name, 'value', cc.value
                           ) ORDER BY cc.id),
                           '[]'::jsonb
                       )
                       FROM mydb.company_contacts cc
                       WHERE cc.company_id = c.id
                   ) AS company_contacts,
                   (
                       SELECT COALESCE(
                           jsonb_agg(jsonb_build_object(
                               'id', ph.id, 'name', ph.name, 'value', ph.value,
                               'branch_id', ph.branch_id, 'city_id', ph.city_id,
                               'city_name', phc.name
                           ) ORDER BY ph.id),
                           '[]'::jsonb
                       )
                       FROM mydb.company_phones ph
                       LEFT JOIN mydb.cities phc ON phc.id = ph.city_id
                       WHERE ph.company_id = c.id
                   ) AS company_phones,
                   (
                       SELECT COALESCE(
                           jsonb_agg(jsonb_build_object(
                               'id', b.id, 'name', b.name, 'address', b.address,
                               'city_id', b.city_id, 'city_name', bc.name
                           ) ORDER BY b.id),
                           '[]'::jsonb
                       )
                       FROM mydb.company_branches b
                       LEFT JOIN mydb.cities bc ON bc.id = b.city_id
                       WHERE b.company_id = c.id
                   ) AS company_branches
            FROM mydb.products p
            JOIN mydb.productgroup pg ON p.group_id = pg.id
            JOIN mydb.companies c ON pg.company_id = c.id
            WHERE p.id = $1
              AND p.deleted_at IS NULL
        """
        return await self.pool.fetchrow(query, item_id)

    async def get_owner_user_id(self, product_id: int) -> int | None:
        """Получить user_id владельца товара одним JOIN-запросом."""
        return await self.pool.fetchval(
            """
            SELECT c.user_id
            FROM mydb.products p
            JOIN mydb.productgroup pg ON p.group_id = pg.id
            JOIN mydb.companies c ON pg.company_id = c.id
            WHERE p.id = $1
            """,
            product_id,
        )

    # --- List (catalog) ---
    async def list_products(
        self,
        city_id: int | None = None,
        category_ids: list[int] | None = None,
        discount_only: bool = False,
        attributes: dict | None = None,
        price_min=None,
        price_max=None,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[asyncpg.Record], int]:
        """
        Каталог товаров с фильтрацией.

        JOIN: products → productgroup → city_company для фильтра по city_id.
        Динамические условия: category, discount, JSONB-атрибуты (OR внутри атрибута), цена.
        """
        # Soft-deleted товары всегда скрыты из каталога.
        conditions = ["p.deleted_at IS NULL"]
        params: list = []
        idx = 1

        if city_id is not None:
            conditions.append(f"cc.city_id = ${idx}")
            params.append(city_id)
            idx += 1

        # Фильтр по категориям
        if category_ids:
            conditions.append(f"pg.category_id = ANY(${idx}::int[])")
            params.append(category_ids)
            idx += 1

        # Только скидочные
        if discount_only:
            conditions.append("p.old_price IS NOT NULL")

        if attributes:
            for attr_name, attr_values in attributes.items():
                if not isinstance(attr_values, list):
                    attr_values = [attr_values]
                conditions.append(f"""EXISTS (
                    SELECT 1 FROM mydb.product_attributes pa_f
                    JOIN mydb.attribute_values av_f ON av_f.id = pa_f.attribute_value_id
                    JOIN mydb.attributes a_f ON a_f.id = av_f.attribute_id
                    WHERE pa_f.product_id = p.id
                      AND a_f.name = ${idx}
                      AND av_f.display_value = ANY(${idx + 1}::text[])
                )""")
                params.append(attr_name)
                params.append(attr_values)
                idx += 2

        # Фильтр по диапазону цены
        if price_min is not None:
            conditions.append(f"p.price >= ${idx}")
            params.append(price_min)
            idx += 1

        if price_max is not None:
            conditions.append(f"p.price <= ${idx}")
            params.append(price_max)
            idx += 1

        # Поиск по названию товара
        if search:
            conditions.append(f"p.name ILIKE ${idx}")
            params.append(search)
            idx += 1

        where_clause = " AND ".join(conditions)
        where_clause_final = f"WHERE {where_clause}" if conditions else ""

        base_join = """
            FROM mydb.products p
            JOIN mydb.productgroup pg ON p.group_id = pg.id
        """
        if city_id is not None:
            base_join += """
            JOIN mydb.city_company cc ON pg.company_id = cc.company_id
            """

        count_query = f"SELECT COUNT(*) {base_join} {where_clause_final}"

        data_query = f"""
            SELECT p.* {base_join}
            {where_clause_final}
            ORDER BY p.created_at DESC
            LIMIT ${idx} OFFSET ${idx + 1}
        """
        params_with_pagination = params + [limit, offset]

        async with self.pool.acquire() as conn:
            total = await conn.fetchval(count_query, *params)
            rows = await conn.fetch(data_query, *params_with_pagination)

        return rows, total

    # --- Update ---
    async def update(self, item_id: int, item: ProductUpdate, mark_manual: bool = False) -> int | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                attr_value_ids = None
                if item.attributes is not None:
                    attr_value_ids = await self._resolve_attributes(conn, item.attributes)

                fields = []
                values = []
                idx = 1

                dump = item.model_dump(exclude={"attributes", "variation_axis_attributes"}, exclude_unset=True)
                if "product_group_id" in dump:
                    dump["group_id"] = dump.pop("product_group_id")
                # пустая строка SKU → NULL
                if "sku" in dump and dump["sku"] == "":
                    dump["sku"] = None

                for key, value in dump.items():
                    fields.append(f"{key} = ${idx}")
                    values.append(value)
                    idx += 1

                # Правка из кабинета владельцем компании. Ставим даже если
                # изменились только атрибуты (dump пустой) — факт правки был.
                if mark_manual:
                    fields.append("manual_edited_at = now()")

                if fields:
                    values.append(item_id)
                    query = f"UPDATE mydb.products SET {', '.join(fields)} WHERE id = ${idx}"
                    try:
                        await conn.execute(query, *values)
                    except asyncpg.UniqueViolationError as e:
                        if 'sku' in str(e):
                            raise ProductExists(f"SKU '{dump.get('sku')}' уже используется в вашей компании")
                        raise ProductExists("Товар с такими параметрами уже существует")

                if attr_value_ids is not None:
                    await _replace_own_attributes(conn, item_id, attr_value_ids)

                return item_id

    async def mark_manual_edit(self, item_id: int) -> None:
        """
        Отметить ручную правку товара владельцем компании (миграция 140).

        Для операций, которые меняют не саму строку товара, а связанные сущности
        (фото, порядок атрибутов) — там триггер updated_at не срабатывает.
        """
        await self.pool.execute(
            "UPDATE mydb.products SET manual_edited_at = now() WHERE id = $1",
            item_id,
        )

    # --- Delete ---
    async def delete(self, item_id: int) -> bool:
        """Удалить товар. True — удалён насовсем, False — оставлен мягко удалённым.

        На товар ссылаются позиции предложений комплектации (`ON DELETE RESTRICT`): предложение
        читает из строки товара название и фото, поэтому такой товар только получает `deleted_at`,
        и его файлы остаются. Запрет ловится, а не проверяется заранее: ссылка может появиться
        между проверкой и удалением. Два класса, потому что RESTRICT отвечает 23503 до
        PostgreSQL 17 и 23001 с 18-й (см. `repositories/users.py`).

        Человек удалил товар сам, поэтому артикул переписывается в надгробие: он снова свободен
        в кабинете, а строка не оживёт от фида, как оживает скрытая импортом.
        """
        async with self.pool.acquire() as conn:
            try:
                async with conn.transaction():
                    await conn.execute("DELETE FROM mydb.products WHERE id = $1", item_id)
            except (asyncpg.ForeignKeyViolationError, asyncpg.RestrictViolationError):
                await conn.execute(_SOFT_DELETE_WITH_TOMBSTONE_SQL, item_id)
                return False
        return True

    # ==================== Images ====================

    # --- Create ---
    async def create_image(
        self,
        image: ProductImageCreate,
        thumbnail_url: str | None = None,
    ) -> int:
        query = """
            INSERT INTO mydb.product_images (product_id, image_url, alt_text, sort_order, thumbnail_url)
            VALUES ($1, $2, $3, $4, $5)
            RETURNING id
        """
        image_id = await self.pool.fetchval(
            query,
            image.product_id, image.image_url, image.alt_text, image.sort_order,
            thumbnail_url,
        )
        await enqueue_embed_job(image_id)  # событийная индексация visual-search
        return image_id

    async def create_image_with_limit(
        self,
        *,
        product_id: int,
        image_url: str,
        thumbnail_url: str | None,
        max_images: int,
        alt_text: str | None = None,
    ) -> dict | None:
        """Create a product image under a product-scoped lock. Returns None if limit is reached."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1, $2)", 42_002, product_id)
                count = await conn.fetchval(
                    "SELECT COUNT(*) FROM mydb.product_images WHERE product_id = $1",
                    product_id,
                )
                if count >= max_images:
                    return None
                row = await conn.fetchrow(
                    """
                    INSERT INTO mydb.product_images (
                        product_id,
                        image_url,
                        alt_text,
                        sort_order,
                        thumbnail_url
                    )
                    VALUES (
                        $1,
                        $2,
                        $3,
                        (
                            SELECT COALESCE(MAX(sort_order), -1) + 1
                            FROM mydb.product_images
                            WHERE product_id = $1
                        ),
                        $4
                    )
                    RETURNING id, product_id, image_url, alt_text, sort_order, thumbnail_url, created_at
                    """,
                    product_id,
                    image_url,
                    alt_text,
                    thumbnail_url,
                )
        await enqueue_embed_job(row["id"])  # вне транзакции: фото уже закоммичено
        return dict(row)

    async def create_images_with_limit(
        self, product_id: int, images: list[dict], max_images: int
    ) -> list[dict] | None:
        """Добавить фото в конец, в переданном порядке, под блокировкой товара.

        Та же блокировка, что у `create_image_with_limit`: два параллельных
        сохранения не обойдут лимит вдвоём. Всё или ничего: None, если вместе с
        уже привязанными выйдет больше `max_images`.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1, $2)", 42_002, product_id)
                count = await conn.fetchval(
                    "SELECT COUNT(*) FROM mydb.product_images WHERE product_id = $1",
                    product_id,
                )
                if count + len(images) > max_images:
                    return None
                rows = await conn.fetch(
                    """
                    WITH base AS (
                        SELECT COALESCE(MAX(sort_order), -1) AS top
                        FROM mydb.product_images
                        WHERE product_id = $1
                    )
                    INSERT INTO mydb.product_images (product_id, image_url, thumbnail_url, sort_order)
                    SELECT $1, t.image_url, t.thumbnail_url, base.top + t.ord
                    FROM unnest($2::text[], $3::text[]) WITH ORDINALITY
                         AS t(image_url, thumbnail_url, ord), base
                    RETURNING id, product_id, image_url, alt_text, sort_order, thumbnail_url, created_at
                    """,
                    product_id,
                    [image["image_url"] for image in images],
                    [image["thumbnail_url"] for image in images],
                )
        added = sorted((dict(row) for row in rows), key=lambda row: row["sort_order"])
        for row in added:
            await enqueue_embed_job(row["id"])  # вне транзакции: фото уже закоммичены
        return added

    async def get_image_by_id(self, image_id: int) -> asyncpg.Record | None:
        """Получить запись изображения по id."""
        return await self.pool.fetchrow(
            "SELECT id, product_id, image_url, thumbnail_url, sort_order "
            "FROM mydb.product_images WHERE id = $1",
            image_id,
        )

    async def update_images_order(
        self, product_id: int, items: list[dict], user_id: int | None = None
    ) -> list[asyncpg.Record]:
        """
        Обновить sort_order одним запросом.
        Если user_id передан — проверяет владение через JOIN (company).
        Если None — пропускает проверку (admin).
        """
        ids = [item["id"] for item in items]
        orders = [item["sort_order"] for item in items]
        async with self.pool.acquire() as conn:
            if user_id is not None:
                result = await conn.execute(
                    """
                    UPDATE mydb.product_images pi
                    SET sort_order = data.sort_order
                    FROM unnest($1::int[], $2::int[]) AS data(id, sort_order)
                    WHERE pi.id = data.id
                      AND pi.product_id = $3
                      AND EXISTS (
                          SELECT 1 FROM mydb.products p
                          JOIN mydb.productgroup pg ON p.group_id = pg.id
                          JOIN mydb.companies c ON pg.company_id = c.id
                          WHERE p.id = $3 AND c.user_id = $4
                      )
                    """,
                    ids, orders, product_id, user_id,
                )
                if result == "UPDATE 0":
                    return None  # нет прав или товар не найден
            else:
                await conn.execute(
                    """
                    UPDATE mydb.product_images pi
                    SET sort_order = data.sort_order
                    FROM unnest($1::int[], $2::int[]) AS data(id, sort_order)
                    WHERE pi.id = data.id AND pi.product_id = $3
                    """,
                    ids, orders, product_id,
                )
            return await conn.fetch(
                "SELECT * FROM mydb.product_images WHERE product_id = $1 ORDER BY sort_order",
                product_id,
            )

    async def get_image_mediabucket_url(self, image_id: int) -> str | None:
        """Получить image_url изображения для последующего удаления."""
        return await self.pool.fetchval(
            "SELECT image_url FROM mydb.product_images WHERE id = $1",
            image_id,
        )

    # --- Read ---
    async def get_images(self, item_id: int) -> list[asyncpg.Record]:
        query = "SELECT * FROM mydb.product_images WHERE product_id = $1 ORDER BY sort_order"
        return await self.pool.fetch(query, item_id)

    async def get_attributes(self, product_id: int) -> list[asyncpg.Record]:
        query = """
            SELECT pa.id, a.id AS attribute_id, a.name AS attribute_name, a.unit AS attribute_unit, av.display_value,
                av.color_hex,
                CASE WHEN a.value_type = 'color' THEN 'color' ELSE 'button' END AS render_type,
                cp.name AS base_color,
                cp.hex_code AS base_color_hex,
                pa.sort_order,
                EXISTS (
                    SELECT 1 FROM mydb.productgroup_variation_attributes pgva
                    JOIN mydb.products p ON p.group_id = pgva.productgroup_id
                    WHERE p.id = $1 AND pgva.attribute_id = a.id
                ) AS is_variation_axis
            FROM mydb.product_attributes pa
            JOIN mydb.attribute_values av ON pa.attribute_value_id = av.id
            JOIN mydb.attributes a ON av.attribute_id = a.id
            LEFT JOIN mydb.color_palette cp ON cp.id = av.base_color_id
            WHERE pa.product_id = $1
            ORDER BY pa.sort_order ASC, pa.id ASC
        """
        return await self.pool.fetch(query, product_id)

    async def get_siblings(self, product_id: int, group_id: int, active_only: bool = True) -> list[asyncpg.Record]:
        """
        Другие активные варианты той же группы с первым изображением
        и значениями атрибутов-осей вариации из productgroup_variation_attributes.
        """
        active_filter = "AND p.is_published = true" if active_only else ""
        query = f"""
            SELECT
                p.id,
                p.name,
                pi.thumbnail_url,
                pi.image_url,
                COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'attr_name', a.name,
                            'render_type', CASE WHEN a.value_type = 'color'
                                                THEN 'color' ELSE 'button' END,
                            'attr_value', av.display_value,
                            'color_hex', av.color_hex,
                            'base_color', cp.name,
                            'base_color_hex', cp.hex_code)
                        ORDER BY a.name
                    ) FILTER (WHERE a.id IS NOT NULL),
                    '[]'::jsonb
                ) AS variation_attrs
            FROM mydb.products p
            LEFT JOIN LATERAL (
                SELECT thumbnail_url, image_url
                FROM mydb.product_images
                WHERE product_id = p.id
                ORDER BY sort_order ASC, id ASC
                LIMIT 1
            ) pi ON true
            LEFT JOIN mydb.productgroup_variation_attributes pgva
                ON pgva.productgroup_id = p.group_id
            LEFT JOIN mydb.attribute_values av_axis
                ON av_axis.attribute_id = pgva.attribute_id
            LEFT JOIN mydb.product_attributes pa
                ON pa.product_id = p.id AND pa.attribute_value_id = av_axis.id
            LEFT JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
            LEFT JOIN mydb.attributes a ON a.id = av.attribute_id
            LEFT JOIN mydb.color_palette cp ON cp.id = av.base_color_id
            WHERE p.group_id = $1
              AND p.id != $2
              AND p.deleted_at IS NULL
              {active_filter}
            GROUP BY p.id, p.name, pi.thumbnail_url, pi.image_url
            ORDER BY p.id
        """
        return await self.pool.fetch(query, group_id, product_id)

    async def get_or_create_attribute_ids_by_names(self, names: list[str]) -> dict[str, int]:
        """Возвращает {name: attribute_id}, создавая атрибуты если они не существуют.

        Имя ищется по ключу и через соответствия имён (NEC-590): ось вариаций
        «Цвет изделия» — та же характеристика, под которую встанут значения
        товаров, иначе ось и значения разошлись бы.
        """
        if not names:
            return {}
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await lock_for_value_writes(conn)
                mapped = {
                    r["name"]: r["attribute_id"]
                    for r in await conn.fetch(
                        """
                        SELECT n AS name, m.attribute_id
                          FROM unnest($1::text[]) AS n
                          JOIN mydb.attribute_name_mappings m
                            ON m.raw_key = mydb.attr_value_key(n) AND m.action = 'map'
                        """,
                        names,
                    )
                }
                own = await _attribute_ids_by_names(conn, [n for n in names if n not in mapped])
        return {name: mapped.get(name) or own[name] for name in names}

    async def reorder_attributes(
        self, product_id: int, items: list[dict]
    ) -> list[asyncpg.Record]:
        ids = [item["id"] for item in items]
        orders = [item["sort_order"] for item in items]
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE mydb.product_attributes pa
                SET sort_order = data.sort_order
                FROM unnest($1::int[], $2::int[]) AS data(id, sort_order)
                WHERE pa.id = data.id AND pa.product_id = $3
                """,
                ids, orders, product_id,
            )
            return await conn.fetch(
                """
                SELECT pa.id, a.id AS attribute_id, a.name AS attribute_name, a.unit AS attribute_unit, av.display_value, pa.sort_order,
                    EXISTS (
                        SELECT 1 FROM mydb.productgroup_variation_attributes pgva
                        JOIN mydb.products p ON p.group_id = pgva.productgroup_id
                        WHERE p.id = $1 AND pgva.attribute_id = a.id
                    ) AS is_variation_axis
                FROM mydb.product_attributes pa
                JOIN mydb.attribute_values av ON pa.attribute_value_id = av.id
                JOIN mydb.attributes a ON av.attribute_id = a.id
                WHERE pa.product_id = $1
                ORDER BY pa.sort_order ASC, pa.id ASC
                """,
                product_id,
            )

    async def get_publish_readiness(
        self,
        product_id: int,
        conn: asyncpg.Connection | None = None,
    ) -> dict:
        """Проверяет готовность товара к публикации.

        Returns:
            dict с ключами:
              image_count (int): количество фото у товара
              missing_axis_attrs (list[str]): незаполненные оси вариации группы
        """
        db = conn or self.pool
        row = await db.fetchrow(
            """
            SELECT
                (SELECT COUNT(*) FROM mydb.product_images WHERE product_id = $1) AS image_count,
                COALESCE(
                    array_agg(a.name) FILTER (
                        WHERE a.id IS NOT NULL AND NOT EXISTS (
                            SELECT 1 FROM mydb.product_attributes pa
                            JOIN mydb.attribute_values av ON pa.attribute_value_id = av.id
                            WHERE pa.product_id = $1 AND av.attribute_id = pgva.attribute_id
                        )
                    ),
                    '{}'::text[]
                ) AS missing_axis_attrs,
                p.price,
                pg.company_id,
                pg.deleted_at AS group_deleted_at,
                pg.is_active AS group_is_active
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            LEFT JOIN mydb.productgroup_variation_attributes pgva ON pgva.productgroup_id = p.group_id
            LEFT JOIN mydb.attributes a ON a.id = pgva.attribute_id
            WHERE p.id = $1
            GROUP BY p.id, p.price, pg.company_id, pg.deleted_at, pg.is_active
            """,
            product_id,
        )
        if row is None:
            return {
                "exists": False,
                "image_count": 0,
                "missing_axis_attrs": [],
                "price": None,
                "company_id": None,
                "group_deleted_at": None,
                "group_is_active": None,
            }
        return {
            "exists": True,
            "image_count": int(row["image_count"]),
            "missing_axis_attrs": [attr for attr in (row["missing_axis_attrs"] or []) if attr is not None],
            "price": row["price"],
            "company_id": row["company_id"],
            "group_deleted_at": row["group_deleted_at"],
            "group_is_active": row["group_is_active"],
        }

    async def mark_product_published(self, conn: asyncpg.Connection, product_id: int) -> bool:
        """Опубликовать товар. True — публикацию включил именно этот вызов.

        Уже опубликованный товар не переписывается: журнал пишет «Опубликовано»
        только тогда, когда импорт правда что-то включил.
        """
        status = await conn.execute(
            "UPDATE mydb.products SET is_published = TRUE "
            "WHERE id = $1 AND is_published IS NOT TRUE",
            product_id,
        )
        return str(status).endswith(" 1")


    # --- Delete ---
    async def delete_image(self, image_id: int):
        query = "DELETE FROM mydb.product_images WHERE id = $1"
        await self.pool.execute(query, image_id)

    # ==================== Import helpers ====================

    async def upsert_import_group(
        self,
        conn: asyncpg.Connection,
        company_id: int,
        group_key: str,
        category_id: int | None,
        source_category_norm: str | None,
        explicit: bool = False,
    ) -> int:
        """Find or create productgroup by import_group_key. Returns group_id.

        Категория ставится, но не стирается: NULL из несопоставленной папки
        оставляет у существующей группы ту категорию, что уже стоит. Снимает её
        только возврат папки в очередь (``assign_import_category``), а не импорт.
        Иначе первый же синк после выкладки снял бы категории у товаров,
        записанных до появления очереди: у компании 62 все 11 папок висели в ней
        с 8 июля 2026 при 3037 опубликованных товарах. Путь пишется всегда — по
        нему сопоставление находит группу.

        Категорию, выбранную человеком (``category_source = 'manual'``), импорт не
        меняет вовсе (миграция 170): папку «декор» сопоставили с разделом, вазы
        разложили по «Вазам», и следующий фид не должен вернуть их в раздел.
        Исключение — ручная группа без категории: она снова следует за папкой.

        Категория проходит через mydb.live_category_id: папку, чью цель объединили
        и ещё не перенацелили в импортёре, импорт ведёт к живой цели, а не в
        удалённый id (строк-надгробий после миграции 168 нет, и FK отбил бы батч).

        ``explicit`` — категория пришла из файла пометкой ``[#id]``: её выбрал
        человек, поэтому она ставится поверх любой и с ``'manual'``. Путь папки
        при этом не трогается: в такой строке папки нет, а стёртый путь оторвал
        бы товар от папки, из которой он пришёл, и «вернуть к папке» перестало
        бы работать.
        """
        if explicit:
            row = await conn.fetchrow(
                """
                INSERT INTO mydb.productgroup
                    (company_id, category_id, import_group_key, category_source)
                VALUES ($1, mydb.live_category_id($2), $3, 'manual')
                ON CONFLICT (company_id, import_group_key)
                    WHERE import_group_key IS NOT NULL
                DO UPDATE SET category_id = EXCLUDED.category_id,
                              category_source = 'manual'
                RETURNING id
                """,
                company_id, category_id, group_key,
            )
            return row["id"]
        row = await conn.fetchrow(
            """
            INSERT INTO mydb.productgroup
                (company_id, category_id, import_group_key, source_category_norm)
            VALUES ($1, mydb.live_category_id($2), $3, $4)
            ON CONFLICT (company_id, import_group_key)
                WHERE import_group_key IS NOT NULL
            DO UPDATE SET category_id = CASE
                              WHEN mydb.productgroup.category_source = 'manual'
                               AND mydb.productgroup.category_id IS NOT NULL
                              THEN mydb.productgroup.category_id
                              ELSE COALESCE(EXCLUDED.category_id, mydb.productgroup.category_id)
                          END,
                          category_source = CASE
                              WHEN mydb.productgroup.category_source = 'manual'
                               AND mydb.productgroup.category_id IS NOT NULL
                              THEN 'manual'
                              ELSE 'import'
                          END,
                          source_category_norm = EXCLUDED.source_category_norm
            RETURNING id
            """,
            company_id, category_id, group_key, source_category_norm,
        )
        return row["id"]

    @staticmethod
    async def check_import_categories(
        conn: asyncpg.Connection, category_ids: list[int]
    ) -> dict[int, str]:
        """Почему категории с пометкой ``[#id]`` нельзя поставить: ``{id: причина}``.

        Объединённая категория годится — запись ведёт её к живой цели. Не
        годятся отсутствующая и непроверенная: на витрину товар с такой не
        выйдет, а раскладка человеком тоже требует проверенную.
        """
        if not category_ids:
            return {}
        rows = await conn.fetch(
            """
            SELECT a.id, c.id AS live_id, c.is_verified
              FROM unnest($1::int[]) AS a(id)
              LEFT JOIN mydb.categories c ON c.id = mydb.live_category_id(a.id)
            """,
            category_ids,
        )
        problems: dict[int, str] = {}
        for row in rows:
            if row["live_id"] is None:
                problems[row["id"]] = "not_found"
            elif not row["is_verified"]:
                problems[row["id"]] = "not_verified"
        return problems

    @staticmethod
    async def current_import_categories(
        conn: asyncpg.Connection, company_id: int, skus: list[str]
    ) -> dict[str, int | None]:
        """``{артикул: категория группы}`` существующих товаров компании."""
        if not skus:
            return {}
        rows = await conn.fetch(
            """
            SELECT p.sku, pg.category_id
              FROM mydb.products p
              JOIN mydb.productgroup pg ON pg.id = p.group_id
             WHERE p.company_id = $1 AND p.sku = ANY($2::text[])
            """,
            company_id, skus,
        )
        return {row["sku"]: row["category_id"] for row in rows}

    async def fetch_import_groups(
        self, conn: asyncpg.Connection, company_id: int, group_keys: list[str]
    ) -> dict[str, tuple]:
        """Индексируемое состояние групп импорта: ``{group_key: (id, category_id, norm)}``.

        Импорт меняет группе категорию и папку отдельно от строки товара, и
        сравнение полей товара такую правку не видит, хотя документ в поиске
        от неё меняется. Читается до и после upsert групп в той же транзакции.
        """
        if not group_keys:
            return {}
        rows = await conn.fetch(
            """
            SELECT import_group_key, id, category_id, source_category_norm
              FROM mydb.productgroup
             WHERE company_id = $1
               AND import_group_key = ANY($2::text[])
            """,
            company_id, group_keys,
        )
        return {
            r["import_group_key"]: (r["id"], r["category_id"], r["source_category_norm"])
            for r in rows
        }

    async def assign_import_category(
        self, company_id: int, norms: list[str], category_id: int | None
    ) -> list[int]:
        """Поставить (или снять, None) категорию группам этих папок компании.

        Ключ — путь папки поставщика, а не наша категория: в одну нашу категорию
        сопоставляют много папок, и перепривязка одной не должна трогать другие.
        Группы с категорией, выбранной человеком, не трогаются (миграция 170):
        ни смена цели, ни возврат папки в очередь не отменяют раскладку.
        Возвращает id затронутых групп — их товары надо переиндексировать.
        """
        unique = list(dict.fromkeys(norms))
        if not unique:
            return []
        rows = await self.pool.fetch(
            """
            UPDATE mydb.productgroup
               SET category_id = $3, category_source = 'import', updated_at = now()
             WHERE company_id = $1
               AND source_category_norm = ANY($2::text[])
               AND deleted_at IS NULL
               AND (category_source = 'import' OR category_id IS NULL)
            RETURNING id
            """,
            company_id, unique, category_id,
        )
        return [row["id"] for row in rows]

    async def upsert_import_product(
        self, conn: asyncpg.Connection, company_id: int, group_id: int, item: ImportProductItem
    ) -> tuple[int, str]:
        """Upsert product by (sku, company_id). Returns (product_id, 'created'|'updated')."""
        existing_id = await conn.fetchval(
            """
            SELECT p.id FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE p.sku = $1 AND pg.company_id = $2
            """,
            item.sku, company_id,
        )

        attr_value_ids = await self._resolve_attributes(conn, item.attributes or {})

        if existing_id is None:
            product_id = await conn.fetchval(
                """
                INSERT INTO mydb.products
                    (group_id, name, sku, price, description, is_published, is_custom,
                     discount_percent, old_price, unit, quantity, brand,
                     about_product, equipment, warranty, extra_info)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
                RETURNING id
                """,
                group_id, item.name, item.sku, item.price, item.description,
                False, item.is_custom, item.discount_percent, item.old_price,
                item.unit, item.quantity, item.brand,
                item.about_product, item.equipment, item.warranty, item.extra_info,
            )
            status = "created"
        else:
            product_id = existing_id
            await conn.execute(
                """
                UPDATE mydb.products SET
                    group_id=$2, name=$3, price=$4, description=$5,
                    is_custom=$6, discount_percent=$7, old_price=$8,
                    unit=$9, quantity=$10, brand=$11,
                    about_product=$12, equipment=$13, warranty=$14, extra_info=$15,
                    deleted_at=NULL
                WHERE id=$1
                """,
                product_id, group_id, item.name, item.price, item.description,
                item.is_custom, item.discount_percent, item.old_price,
                item.unit, item.quantity, item.brand,
                item.about_product, item.equipment, item.warranty, item.extra_info,
            )
            status = "updated"

        await _replace_import_attributes(
            conn, [product_id], [(product_id, av_id, i) for i, av_id in enumerate(attr_value_ids)]
        )

        return product_id, status

    # ==================== Bulk import (batch upsert) ====================

    @staticmethod
    async def adopt_keyless_import_groups(
        conn: asyncpg.Connection, company_id: int, key_skus: list[tuple[str, str]]
    ) -> int:
        """Отдать ключ импорта группе, заведённой руками, вместо новой группы.

        Товар, созданный в кабинете, живёт в группе без ``import_group_key``. Без
        этого шага импорт того же артикула заводил новую группу и переносил товар
        туда, а старая оставалась пустой — вместе с осями вариантов. С выгрузкой
        каталога это стало бы обычным делом: у такого товара файл и берут.

        ``key_skus`` — пары (ключ группы, артикул) в порядке строк; ключ достаётся
        группе первого существующего товара с ним. Не трогаются группы с ключом,
        удалённые и чужие, и ключ, который у компании уже есть: уникальный индекс
        ``(company_id, import_group_key)`` покрывает и удалённые группы.
        Возвращает, скольким группам отдан ключ.
        """
        if not key_skus:
            return 0
        keys = [key for key, _ in key_skus]
        skus = [sku for _, sku in key_skus]
        status = await conn.execute(
            """
            WITH wanted AS (
                SELECT DISTINCT ON (w.key) w.key, p.group_id
                  FROM unnest($2::text[], $3::text[]) WITH ORDINALITY AS w(key, sku, ord)
                  JOIN mydb.products p ON p.company_id = $1 AND p.sku = w.sku
                 ORDER BY w.key, w.ord
            ),
            claim AS (
                SELECT DISTINCT ON (group_id) key, group_id
                  FROM wanted
                 ORDER BY group_id, key
            )
            UPDATE mydb.productgroup pg
               SET import_group_key = c.key
              FROM claim c
             WHERE pg.id = c.group_id
               AND pg.company_id = $1
               AND pg.import_group_key IS NULL
               AND pg.deleted_at IS NULL
               AND NOT EXISTS (
                   SELECT 1 FROM mydb.productgroup other
                    WHERE other.company_id = $1 AND other.import_group_key = c.key
               )
            """,
            company_id, keys, skus,
        )
        return int(status.rsplit(" ", 1)[-1] or 0)

    async def prefetch_import_product_ids(
        self, conn: asyncpg.Connection, company_id: int, skus: list[str]
    ) -> dict[str, int]:
        """Map {sku: product_id} for existing products of the company. One query."""
        unique = list(dict.fromkeys(s for s in skus if s))
        if not unique:
            return {}
        rows = await conn.fetch(
            """
            SELECT sku, id FROM mydb.products
            WHERE company_id = $1 AND sku = ANY($2::text[])
            """,
            company_id, unique,
        )
        return {row["sku"]: row["id"] for row in rows}

    @staticmethod
    async def fetch_import_state(
        conn: asyncpg.Connection, product_ids: list[int]
    ) -> dict[int, dict]:
        """Текущие значения тех полей, которые пишет импорт, плюс характеристики.

        Читается в той же транзакции, что и запись: сравнение с пришедшим решает,
        переписывать ли товар и что записать в журнал. Характеристики — список
        id значений в их порядке, как их кладёт `replace_product_attributes_bulk`.
        """
        if not product_ids:
            return {}
        rows = await conn.fetch(
            """
            SELECT p.id, p.group_id, p.name, p.price, p.description, p.is_custom,
                   p.discount_percent, p.old_price, p.unit, p.quantity, p.brand,
                   p.about_product, p.equipment, p.warranty, p.extra_info,
                   p.deleted_at, p.is_published,
                   COALESCE(
                       (SELECT array_agg(pa.attribute_value_id
                                         ORDER BY pa.sort_order, pa.attribute_value_id)
                        FROM mydb.product_attributes pa
                        WHERE pa.product_id = p.id AND pa.source = 'import'),
                       '{}'::int[]
                   ) AS attribute_value_ids,
                   -- Какие значения у товара уже есть, по имени и значению без
                   -- учёта регистра: импорт пишет «С заглавной», и без этого
                   -- «IP44», набранное в кабинете, стало бы «Ip44».
                   COALESCE(
                       (SELECT json_agg(json_build_array(
                                   lower(a.name), lower(av.display_value), av.id))
                        FROM mydb.product_attributes pa
                        JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
                        JOIN mydb.attributes a ON a.id = av.attribute_id
                        WHERE pa.product_id = p.id AND pa.source = 'import'),
                       '[]'::json
                   ) AS attribute_pairs,
                   -- Порядок тот же, в котором `attach_images` сравнивает набор.
                   COALESCE(
                       (SELECT array_agg(pi.image_url ORDER BY pi.sort_order, pi.id)
                        FROM mydb.product_images pi
                        WHERE pi.product_id = p.id),
                       '{}'::text[]
                   ) AS image_urls,
                   -- Те же фото адресами поставщика (NULL — загружено в кабинете
                   -- или прикреплено до миграции 192).
                   COALESCE(
                       (SELECT array_agg(pi.source_url ORDER BY pi.sort_order, pi.id)
                        FROM mydb.product_images pi
                        WHERE pi.product_id = p.id),
                       '{}'::text[]
                   ) AS source_image_urls
            FROM mydb.products p
            WHERE p.id = ANY($1::int[])
            """,
            product_ids,
        )
        return {
            row["id"]: {
                **{
                    k: row[k] for k in row.keys()
                    if k not in (
                        "id", "attribute_value_ids", "attribute_pairs",
                        "image_urls", "source_image_urls",
                    )
                },
                "attribute_value_ids": list(row["attribute_value_ids"] or []),
                "attribute_pairs": _attribute_pairs(row["attribute_pairs"]),
                "image_urls": list(row["image_urls"] or []),
                "source_image_urls": list(row["source_image_urls"] or []),
            }
            for row in rows
        }

    @staticmethod
    async def resolve_attributes_bulk(
        conn: asyncpg.Connection, pairs: set[tuple[str, str]]
    ) -> dict[tuple[str, str], list[int]]:
        """Resolve a whole batch of (name, value) attribute pairs to attribute_value ids.

        A fixed handful of bulk queries: names first, then values through
        `_resolve_value_ids` (mappings → canon → raw). One pair may become several
        ids («Хром;белый» → Хром, Белый) or none (a mapping says «не значение»).
        Returns {(name, value): [attribute_value_id, ...]}.
        """
        if not pairs:
            return {}

        # 1. Имена: соответствие нашей характеристике (с пересчётом единицы)
        #    либо своя характеристика по ключу имени (NEC-590).
        named = await _resolve_names(conn, sorted(pairs))

        # 2. Значения — через соответствия, канон и разбор наборов (NEC-591).
        resolved = await _resolve_value_ids(conn, list(named.values()))
        return {pair: resolved[named[pair]] for pair in pairs}

    async def bulk_insert_import_products(
        self, conn: asyncpg.Connection, items: list[tuple[int, ImportProductItem]]
    ) -> dict[str, int]:
        """Insert new products in one statement. items: list of (group_id, item). Returns {sku: id}."""
        if not items:
            return {}
        rows = await conn.fetch(
            """
            INSERT INTO mydb.products
                (group_id, name, sku, price, description, is_published, is_custom,
                 discount_percent, old_price, unit, quantity, brand,
                 about_product, equipment, warranty, extra_info)
            SELECT * FROM unnest(
                $1::int[], $2::text[], $3::text[], $4::numeric[], $5::text[],
                $6::bool[], $7::bool[], $8::int[], $9::numeric[], $10::text[],
                $11::numeric[], $12::text[], $13::text[], $14::text[], $15::text[], $16::text[]
            )
            RETURNING sku, id
            """,
            [g for g, _ in items],
            [it.name for _, it in items],
            [it.sku for _, it in items],
            [it.price for _, it in items],
            [it.description for _, it in items],
            [False] * len(items),
            [it.is_custom for _, it in items],
            [it.discount_percent for _, it in items],
            [it.old_price for _, it in items],
            [it.unit for _, it in items],
            [it.quantity for _, it in items],
            [it.brand for _, it in items],
            [it.about_product for _, it in items],
            [it.equipment for _, it in items],
            [it.warranty for _, it in items],
            [it.extra_info for _, it in items],
        )
        return {row["sku"]: row["id"] for row in rows}

    async def bulk_update_import_products(
        self, conn: asyncpg.Connection, items: list[tuple[int, int, ImportProductItem]]
    ) -> None:
        """Update existing products in one statement. items: list of (product_id, group_id, item)."""
        if not items:
            return
        await conn.execute(
            """
            UPDATE mydb.products AS p SET
                group_id = d.group_id, name = d.name, price = d.price,
                description = d.description, is_custom = d.is_custom,
                discount_percent = d.discount_percent, old_price = d.old_price,
                unit = d.unit, quantity = d.quantity, brand = d.brand,
                about_product = d.about_product, equipment = d.equipment,
                warranty = d.warranty, extra_info = d.extra_info,
                deleted_at = NULL
            FROM unnest(
                $1::int[], $2::int[], $3::text[], $4::numeric[], $5::text[],
                $6::bool[], $7::int[], $8::numeric[], $9::text[], $10::numeric[],
                $11::text[], $12::text[], $13::text[], $14::text[], $15::text[]
            ) AS d(id, group_id, name, price, description, is_custom,
                   discount_percent, old_price, unit, quantity, brand,
                   about_product, equipment, warranty, extra_info)
            WHERE p.id = d.id
            """,
            [pid for pid, _, _ in items],
            [g for _, g, _ in items],
            [it.name for _, _, it in items],
            [it.price for _, _, it in items],
            [it.description for _, _, it in items],
            [it.is_custom for _, _, it in items],
            [it.discount_percent for _, _, it in items],
            [it.old_price for _, _, it in items],
            [it.unit for _, _, it in items],
            [it.quantity for _, _, it in items],
            [it.brand for _, _, it in items],
            [it.about_product for _, _, it in items],
            [it.equipment for _, _, it in items],
            [it.warranty for _, _, it in items],
            [it.extra_info for _, _, it in items],
        )

    async def replace_product_attributes_bulk(
        self,
        conn: asyncpg.Connection,
        product_ids: list[int],
        attr_rows: list[tuple[int, int, int]],
    ) -> None:
        """Replace the feed-owned attributes of the given products (enrichment stays).

        attr_rows: list of (product_id, attribute_value_id, sort_order).
        """
        await _replace_import_attributes(conn, product_ids, attr_rows)

    async def existing_import_product_skus(
        self, company_id: int, skus: list[str]
    ) -> set[str]:
        unique_skus = list(dict.fromkeys(sku for sku in skus if sku))
        if not unique_skus:
            return set()
        rows = await self.pool.fetch(
            """
            SELECT DISTINCT p.sku
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE pg.company_id = $1
              AND p.sku = ANY($2::text[])
            """,
            company_id,
            unique_skus,
        )
        return {row["sku"] for row in rows}

    async def attach_images(
        self, conn: asyncpg.Connection, product_id: int, image_urls: list[str], publish: bool,
        company_id: int | None = None,
        thumbnail_urls: list[str | None] | None = None,
        source_urls: list[str] | None = None,
    ) -> bool:
        """Replace product images, но только если набор изменился.

        Возвращает True, если набор фото заменён. Дописанные превью при том же
        наборе заменой не считаются: для журнала это не событие.

        Сравнивает входной упорядоченный список URL с текущим у товара; при
        совпадении выходит без изменений (идемпотентно — ни DELETE/INSERT, ни
        пере-эмбеддинга в visual-search). Publication is handled by ProductImportService.

        Те же файлы в другом порядке — не новый набор: строки остаются, меняется
        только `sort_order` (и возвращается True — порядок в карточке и в поиске
        другой). Поставщики переставляют фото в фиде от выгрузки к выгрузке, и
        удаление со вставкой пересчитывало бы эмбеддинги тех же картинок, а
        visual-search ради каждого качает оригинал из бакета.

        thumbnail_urls (если передан) — превью, по одному на каждый URL. Когда
        набор фото не изменился, но превью разошлись (типично: в БД NULL у фото,
        импортированных до проброса превью), обновляем только thumbnail_url —
        без DELETE/INSERT и без пере-эмбеддинга.

        source_urls (если передан) — адреса тех же фото у поставщика, по одному
        на каждый URL. По ним следующий импорт узнаёт, что набор в фиде прежний,
        и не качает фото заново (`fetch_import_state`). При том же наборе
        дописываются так же точечно, как превью."""
        if company_id is not None:
            owner = await conn.fetchval(
                """
                SELECT pg.company_id FROM mydb.products p
                JOIN mydb.productgroup pg ON pg.id = p.group_id
                WHERE p.id = $1
                """,
                product_id,
            )
            if owner != company_id:
                raise ValueError(f"product_id={product_id} не принадлежит company_id={company_id}")
        thumbnails: list[str | None] = (
            list(thumbnail_urls) if thumbnail_urls is not None
            else [None] * len(image_urls)
        )
        sources: list[str | None] = (
            list(source_urls) if source_urls is not None
            else [None] * len(image_urls)
        )
        current = await conn.fetch(
            "SELECT id, image_url, thumbnail_url, source_url, sort_order FROM mydb.product_images "
            "WHERE product_id = $1 ORDER BY sort_order, id",
            product_id,
        )
        current_urls = [r["image_url"] for r in current]
        if sorted(current_urls) == sorted(image_urls):
            reordered = current_urls != list(image_urls)
            if reordered:
                # Каждой позиции — своя строка с этим файлом (файл может стоять
                # в наборе дважды), в прежнем порядке среди одинаковых.
                by_url: dict[str, list] = {}
                for row in current:
                    by_url.setdefault(row["image_url"], []).append(row)
                current = [by_url[url].pop(0) for url in image_urls]
                moved_rows = [
                    (row["id"], position)
                    for position, row in enumerate(current, start=1)
                    if row["sort_order"] != position
                ]
                await conn.executemany(
                    "UPDATE mydb.product_images SET sort_order = $2 WHERE id = $1",
                    moved_rows,
                )
            # Файлы те же — не трогаем строки и не пере-эмбеддим, но превью
            # могло появиться (или смениться размер) — дозаписываем.
            if thumbnail_urls is not None:
                stale = [
                    (row["id"], thumb)
                    for row, thumb in zip(current, thumbnails, strict=True)
                    if thumb is not None and row["thumbnail_url"] != thumb
                ]
                if stale:
                    await conn.executemany(
                        "UPDATE mydb.product_images SET thumbnail_url = $2 WHERE id = $1",
                        stale,
                    )
            if source_urls is not None:
                moved = [
                    (row["id"], source)
                    for row, source in zip(current, sources, strict=True)
                    if row.get("source_url") != source
                ]
                if moved:
                    await conn.executemany(
                        "UPDATE mydb.product_images SET source_url = $2 WHERE id = $1",
                        moved,
                    )
            return reordered
        await conn.execute(
            "DELETE FROM mydb.product_images WHERE product_id = $1", product_id
        )
        if image_urls:
            rows = await conn.fetch(
                """
                INSERT INTO mydb.product_images
                    (product_id, image_url, thumbnail_url, source_url, sort_order)
                SELECT $1, url, thumb, source, ord
                FROM unnest($2::text[], $3::text[], $4::text[])
                     WITH ORDINALITY AS t(url, thumb, source, ord)
                RETURNING id
                """,
                product_id, list(image_urls), thumbnails, sources,
            )
            for r in rows:  # событийная индексация visual-search (enqueue_missing добьёт потери)
                await enqueue_embed_job(r["id"])
        return True

    async def count_deletable_products(self, company_id: int, all_skus: list[str]) -> int:
        """Count products that delete_missing_products would remove (same predicate:
        has a SKU and it is not in all_skus). Returns 0 for empty all_skus — apply
        refuses to delete with an empty file, so nothing would be removed. Pure read."""
        unique_skus = list(dict.fromkeys(sku for sku in all_skus if sku))
        if not unique_skus:
            return 0
        count = await self.pool.fetchval(
            """
            SELECT count(*)
            FROM mydb.products
            WHERE sku IS NOT NULL AND NOT (sku = ANY($2::text[]))
              AND group_id IN (SELECT id FROM mydb.productgroup WHERE company_id = $1)
              AND deleted_at IS NULL
            """,
            company_id, unique_skus,
        )
        return int(count or 0)

    async def delete_missing_products(
        self, company_id: int, all_skus: list[str]
    ) -> list[dict]:
        """Soft-delete products of company whose SKU is not in all_skus.

        Помечает ``deleted_at = now()`` вместо физического удаления (товар можно
        воскресить upsert-ом или откатить вручную). ``AND deleted_at IS NULL`` —
        повторный вызов не трогает уже помеченные. Возвращает список удалённых
        как ``{"product_id": int, "sku": str|None}`` для аудита.

        **Товары без SKU не трогаем.** Импорт сопоставляет каталог с файлом по
        артикулу, а у товара без артикула сопоставлять нечего: он заведён руками
        и в выгрузке поставщика не может появиться ни при каких условиях. Раньше
        предикат читал ``sku IS NULL OR ...``, то есть трактовал отсутствие
        свидетельства как свидетельство отсутствия — и первый же finalize сносил
        всё, что компания создала в кабинете (23 из 38 потерянных товаров
        компании 41 были именно такими). На момент правки живых товаров без SKU
        нет ни у одной компании с импортом, так что ни один рабочий фид это не
        задевает.
        """
        rows = await self.pool.fetch(
            """
            UPDATE mydb.products
               SET deleted_at = now()
            WHERE sku IS NOT NULL AND NOT (sku = ANY($2::text[]))
              AND group_id IN (SELECT id FROM mydb.productgroup WHERE company_id = $1)
              AND deleted_at IS NULL
            RETURNING id, sku
            """,
            company_id, all_skus,
        )
        return [{"product_id": row["id"], "sku": row["sku"]} for row in rows]

    async def delete_empty_groups(self, company_id: int) -> int:
        """Hard-delete productgroups with no product rows at all. Returns count.

        Важно: проверяем отсутствие ЛЮБЫХ строк products (без фильтра по
        deleted_at). Группа, в которой остались soft-deleted товары, не пустая:
        её строки products всё ещё ссылаются на группу (FK group_id +
        триггер prevent_hard_delete_productgroup, который бросает исключение,
        если в группе есть товары), а сами товары нужны для воскрешения
        повторным upsert-ом. Если фильтровать по deleted_at IS NULL, DELETE
        заденет группы с одними soft-deleted товарами → триггер бросит
        исключение → finalize вернёт 500 → apply-джоба зависнет на finalizing.
        """
        result = await self.pool.execute(
            """
            DELETE FROM mydb.productgroup
            WHERE company_id = $1
              AND NOT EXISTS (
                  SELECT 1 FROM mydb.products
                  WHERE group_id = productgroup.id
              )
            """,
            company_id,
        )
        return int(result.split()[-1])

    # ==================== Helpers ====================

    @staticmethod
    async def _resolve_attributes(
        conn: asyncpg.Connection, attributes: dict[str, str | list[str]]
    ) -> list[int]:
        """
        Принимает произвольные {ключ: значение}, находит или создаёт записи
        в attributes/attribute_values. Возвращает attribute_value_ids.
        """
        if not attributes:
            return []

        # Та же дорога, что у импорта: соответствия имён, затем соответствия
        # значений, канон, разбор наборов. Список — несколько значений одной
        # характеристики из карточки.
        pairs: list[tuple[str, str]] = []
        for attr_name, val in attributes.items():
            if not val or not str(val).strip():
                continue
            raws = [str(v) for v in val] if isinstance(val, list) else [str(val)]
            pairs += [(attr_name, r) for r in raws if r.strip()]

        named = await _resolve_names(conn, pairs)
        resolved = await _resolve_value_ids(conn, list(named.values()))

        attribute_value_ids: list[int] = []
        for pair in pairs:
            for av_id in resolved[named[pair]]:
                if av_id not in attribute_value_ids:
                    attribute_value_ids.append(av_id)

        return attribute_value_ids
