"""Соответствия имён характеристик: решение, применение задним числом, отмена (NEC-590).

Решение об имени поставщика («Ширина (см)», «Цвет изделия», «тсвет») принимается
один раз и сразу применяется к товарам: значения переезжают на нашу
характеристику — с пересчётом единицы и через те же соответствия значений, что
у записи, — а характеристика поставщика удаляется. Дальше то же решение
применяет сама запись (`repositories/products._resolve_names`), поэтому
следующий фид имя не вернёт.

Методы работают на переданном соединении: транзакцию держит сервис.
"""

import json
from decimal import Decimal

import asyncpg

from app.repositories.attribute_mappings import lock_for_decision
from app.repositories.products import _resolve_value_ids
from app.utils.units import unit_factor

ACTIONS = ("map", "keep", "skip")

# Значение в единице нашей характеристики — то же выражение, что у записи
# (`products._NAME_MAPPING_SQL`): задним числом и при следующем импорте одно
# написание должно превращаться в одно и то же.
_CONVERTED_SQL = """
    SELECT av.id, av.display_value, av.color_hex, av.base_color_id, av.numeric_value,
           av.sort_order, av.is_canonical,
           CASE WHEN $2 OR $3::numeric <> 1
                THEN coalesce(mydb.attr_convert_value(av.display_value, $3::numeric, $4::text),
                              CASE WHEN $3::numeric = 1 THEN av.display_value END)
                ELSE av.display_value
           END AS value
      FROM mydb.attribute_values av
     WHERE av.attribute_id = $1
     ORDER BY av.id
"""


class AttributeNameMappingRepository:
    @staticmethod
    async def decide(
        conn: asyncpg.Connection,
        attribute_id: int,
        action: str,
        target_attribute_id: int | None,
        factor: Decimal | None,
        source_unit: str | None,
        decided_by: str,
    ) -> list[tuple[int, int]]:
        """Записать решение об имени и применить его к товарам.

        `attribute_id` — характеристика поставщика из очереди. Возвращает
        затронутые товары как `(company_id, product_id)` — для пересинка в
        поиске. `keep` и `skip` товары не трогают. Ошибки ввода — `ValueError`
        (400), нет характеристики — `LookupError` (404).
        """
        if action not in ACTIONS:
            raise ValueError(f"Неизвестное действие «{action}»")
        await lock_for_decision(conn)
        source = await conn.fetchrow(
            "SELECT id, name, value_type, unit, is_filterable, filter_type"
            "  FROM mydb.attributes WHERE id = $1 FOR UPDATE",
            attribute_id,
        )
        if source is None:
            raise LookupError("Характеристика не найдена")
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM mydb.category_attributes WHERE attribute_id = $1)", attribute_id
        ):
            # Решают по именам поставщиков, а не по нашим: характеристика из
            # набора категории — уже канон, и сведение увело бы её из наборов.
            raise ValueError("Характеристика стоит в наборах категорий: сначала уберите её оттуда")
        if await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM mydb.attribute_name_mappings"
            "                WHERE raw_key = mydb.attr_value_key($1) AND action = 'map')",
            source["name"],
        ):
            # Старое решение хранит то, чем его отменить; новое поверх стёрло бы это.
            raise ValueError("По этому имени уже есть решение: сначала отмените его")

        touched: list[tuple[int, int]] = []
        undo: dict | None = None
        target_id: int | None = None
        if action == "map":
            if target_attribute_id is None:
                raise ValueError("Укажите, к какой характеристике свести")
            if target_attribute_id == attribute_id:
                raise ValueError("Нельзя свести характеристику к самой себе")
            target = await conn.fetchrow(
                "SELECT id, name, value_type, unit FROM mydb.attributes WHERE id = $1 FOR UPDATE",
                target_attribute_id,
            )
            if target is None:
                raise ValueError("Характеристика, к которой сводят, не найдена")
            if await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM mydb.attribute_name_mappings"
                "                WHERE raw_key = mydb.attr_value_key($1) AND action = 'map')",
                target["name"],
            ):
                raise ValueError(f"«{target['name']}» сама сведена к другой характеристике")
            if await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM mydb.attribute_name_mappings WHERE attribute_id = $1)",
                attribute_id,
            ):
                raise ValueError("К этой характеристике уже сведены другие имена: сначала отмените их")
            if factor is None:
                factor = Decimal(1)
                if source_unit:
                    known = unit_factor(source_unit, target["unit"])
                    if known is None:
                        raise ValueError(
                            f"Не знаю, как пересчитать «{source_unit}» в «{target['unit'] or '—'}»:"
                            " укажите множитель"
                        )
                    factor = known
            if factor <= 0:
                raise ValueError("Множитель должен быть больше нуля")
            target_id = target["id"]
            touched, undo = await _apply(conn, source, target, factor, source_unit)

        await conn.execute(
            """
            INSERT INTO mydb.attribute_name_mappings
                   (raw_key, raw_name, action, attribute_id, factor, source_unit,
                    decided_by, undo, product_count)
            VALUES (mydb.attr_value_key($1), $1, $2, $3, $4, $5, $6, $7::jsonb, $8)
            ON CONFLICT (raw_key) DO UPDATE
               SET raw_name = EXCLUDED.raw_name,
                   action = EXCLUDED.action,
                   attribute_id = EXCLUDED.attribute_id,
                   factor = EXCLUDED.factor,
                   source_unit = EXCLUDED.source_unit,
                   decided_by = EXCLUDED.decided_by,
                   undo = EXCLUDED.undo,
                   product_count = EXCLUDED.product_count,
                   created_at = now()
            """,
            source["name"], action, target_id, factor if action == "map" else Decimal(1),
            (source_unit or None) if action == "map" else None, decided_by,
            # Словарём, не строкой: jsonb кодирует само соединение (`init_db`).
            undo,
            len(touched),
        )
        return touched

    @staticmethod
    async def undo(conn: asyncpg.Connection, mapping_id: int) -> list[tuple[int, int]]:
        """Отменить решение: вернуть характеристику поставщика, её значения и
        связи товаров, убрать связи, которые решение добавило.

        Возвращает то, что решение записало, а не «как было бы сейчас»: если
        после него шли импорты или решения по значениям, связи, которых уже
        нет, не воскрешаются сверх записанного. Нет решения — `LookupError`.
        """
        await lock_for_decision(conn)
        row = await conn.fetchrow(
            "SELECT id, raw_name, action, undo FROM mydb.attribute_name_mappings WHERE id = $1 FOR UPDATE",
            mapping_id,
        )
        if row is None:
            raise LookupError("Решение не найдено")
        await conn.execute("DELETE FROM mydb.attribute_name_mappings WHERE id = $1", mapping_id)
        if row["action"] != "map" or row["undo"] is None:
            return []
        # Первые решения записали `undo` строкой внутри jsonb (закодировано
        # дважды); миграция 199 их развернула, а это — на случай, если нет.
        undo = json.loads(row["undo"]) if isinstance(row["undo"], str) else row["undo"]
        attr = undo["attribute"]

        # Характеристика могла остаться (на ней были значения, которые не
        # пересчитались) — тогда значения возвращаются в неё.
        source_id = await conn.fetchval(
            "SELECT id FROM mydb.attributes WHERE mydb.attr_value_key(name) = mydb.attr_value_key($1)",
            attr["name"],
        )
        if source_id is None:
            source_id = await conn.fetchval(
                """
                INSERT INTO mydb.attributes (id, name, value_type, unit, is_filterable, filter_type)
                VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING id
                """,
                attr["id"], attr["name"], attr["value_type"], attr["unit"],
                attr["is_filterable"], attr["filter_type"],
            )

        product_ids: set[int] = set()
        for value in undo["values"]:
            await conn.execute(
                """
                INSERT INTO mydb.attribute_values
                       (attribute_id, display_value, color_hex, base_color_id, numeric_value,
                        sort_order, is_canonical)
                VALUES ($1, $2, $3, $4, $5::numeric, $6, $7)
                ON CONFLICT DO NOTHING
                """,
                source_id, value["display_value"], value["color_hex"], value["base_color_id"],
                Decimal(value["numeric_value"]) if value["numeric_value"] is not None else None,
                value["sort_order"], value["is_canonical"],
            )
            value_id = await conn.fetchval(
                "SELECT id FROM mydb.attribute_values WHERE attribute_id = $1"
                " AND mydb.attr_value_key(display_value) = mydb.attr_value_key($2)",
                source_id, value["display_value"],
            )
            links = value["links"]
            # Товар мог быть удалён совсем — связь без него не вставить.
            restored = await conn.fetch(
                """
                INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order, source)
                SELECT t.product_id, $1::int, t.sort_order, t.source
                  FROM unnest($2::int[], $3::int[], $4::text[]) AS t(product_id, sort_order, source)
                  JOIN mydb.products p ON p.id = t.product_id
                ON CONFLICT (product_id, attribute_value_id) DO NOTHING
                RETURNING product_id
                """,
                value_id, [x[0] for x in links], [x[1] for x in links], [x[2] for x in links],
            )
            product_ids.update(r["product_id"] for r in restored)

        added = undo["added"]
        if added:
            gone = await conn.fetch(
                """
                DELETE FROM mydb.product_attributes pa
                 USING unnest($1::int[], $2::int[]) AS t(product_id, value_id)
                 WHERE pa.product_id = t.product_id AND pa.attribute_value_id = t.value_id
             RETURNING pa.product_id
                """,
                [x[0] for x in added], [x[1] for x in added],
            )
            product_ids.update(r["product_id"] for r in gone)

        # Оси вариаций: вернуть характеристику поставщика группам, а нашу снять
        # там, где её поставило решение.
        await conn.execute(
            """
            INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id)
            SELECT g.id, $2::int FROM mydb.productgroup g WHERE g.id = ANY($1::int[])
            ON CONFLICT DO NOTHING
            """,
            undo["productgroup_ids"], source_id,
        )
        await conn.execute(
            "DELETE FROM mydb.productgroup_variation_attributes"
            " WHERE attribute_id = $2 AND productgroup_id = ANY($1::int[])",
            undo["productgroup_added"], undo["target_id"],
        )
        return await _with_companies(conn, sorted(product_ids))

    @staticmethod
    async def queue(
        conn: asyncpg.Connection,
        *,
        include_skipped: bool,
        search: str | None,
        limit: int,
        offset: int,
    ) -> list[dict]:
        """Имена поставщиков без решения, по убыванию числа товаров.

        Имя поставщика — характеристика не из наборов категорий, у которой есть
        живые товары. `keep` и `map` из очереди уходят; `skip` («нейронка не
        уверена») видит только человек.
        """
        rows = await conn.fetch(
            """
            WITH usage AS (
                SELECT av.attribute_id, count(DISTINCT p.id)::int AS product_count,
                       count(DISTINCT av.id)::int AS value_count
                  FROM mydb.attribute_values av
                  JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
                  JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
                 WHERE av.attribute_id NOT IN (SELECT attribute_id FROM mydb.category_attributes)
                 GROUP BY av.attribute_id
            )
            SELECT a.id AS attribute_id, a.name, a.value_type, a.unit,
                   u.product_count, u.value_count,
                   (m.action = 'skip') IS TRUE AS skipped
              FROM usage u
              JOIN mydb.attributes a ON a.id = u.attribute_id
              LEFT JOIN mydb.attribute_name_mappings m
                     ON m.raw_key = mydb.attr_value_key(a.name)
             WHERE (m.action IS NULL OR ($1 AND m.action = 'skip'))
               AND ($2::text IS NULL OR mydb.attr_value_key(a.name) LIKE '%' || mydb.attr_value_key($2) || '%')
             ORDER BY u.product_count DESC, a.id
             LIMIT $3 OFFSET $4
            """,
            include_skipped, search, limit, offset,
        )
        if not rows:
            return []
        attribute_ids = [r["attribute_id"] for r in rows]

        values: dict[int, list[dict]] = {aid: [] for aid in attribute_ids}
        for r in await conn.fetch(
            """
            SELECT attribute_id, display_value, product_count FROM (
                SELECT av.attribute_id, av.display_value, count(*)::int AS product_count,
                       row_number() OVER (PARTITION BY av.attribute_id
                                          ORDER BY count(*) DESC, av.id) AS rn
                  FROM mydb.attribute_values av
                  JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
                 WHERE av.attribute_id = ANY($1::int[])
                 GROUP BY av.id
            ) x
             WHERE rn <= 5
             ORDER BY attribute_id, rn
            """,
            attribute_ids,
        ):
            values[r["attribute_id"]].append(
                {"display_value": r["display_value"], "product_count": r["product_count"]}
            )
        categories: dict[int, list[dict]] = {aid: [] for aid in attribute_ids}
        for r in await conn.fetch(
            """
            SELECT attribute_id, category, product_count FROM (
                SELECT av.attribute_id, c.name AS category, count(DISTINCT p.id)::int AS product_count,
                       row_number() OVER (PARTITION BY av.attribute_id
                                          ORDER BY count(DISTINCT p.id) DESC, c.id) AS rn
                  FROM mydb.attribute_values av
                  JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
                  JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
                  JOIN mydb.productgroup pg ON pg.id = p.group_id
                  JOIN mydb.categories c ON c.id = pg.category_id
                 WHERE av.attribute_id = ANY($1::int[])
                 GROUP BY av.attribute_id, c.id
            ) x
             WHERE rn <= 3
             ORDER BY attribute_id, rn
            """,
            attribute_ids,
        ):
            categories[r["attribute_id"]].append(
                {"name": r["category"], "product_count": r["product_count"]}
            )

        return [
            {
                "attribute_id": r["attribute_id"],
                "name": r["name"],
                "kind": r["value_type"],
                "unit": r["unit"],
                "product_count": r["product_count"],
                "value_count": r["value_count"],
                "skipped": r["skipped"],
                "values": values[r["attribute_id"]],
                "categories": categories[r["attribute_id"]],
            }
            for r in rows
        ]

    @staticmethod
    async def canon(conn: asyncpg.Connection) -> list[dict]:
        """Наши характеристики — те, что стоят в наборах категорий: к ним сводят."""
        rows = await conn.fetch(
            """
            SELECT a.id, a.name, a.value_type AS kind, a.unit,
                   mydb.attr_value_key(a.name) AS key
              FROM mydb.attributes a
             WHERE a.id IN (SELECT attribute_id FROM mydb.category_attributes)
             ORDER BY a.name
            """
        )
        return [dict(r) for r in rows]

    @staticmethod
    async def mappings(conn: asyncpg.Connection, attribute_id: int | None) -> list[dict]:
        """Принятые решения; с `attribute_id` — имена, сведённые к этой характеристике."""
        rows = await conn.fetch(
            """
            SELECT m.id, m.raw_name, m.action, m.attribute_id, a.name AS attribute_name,
                   m.factor, m.source_unit, m.decided_by, m.product_count, m.created_at
              FROM mydb.attribute_name_mappings m
              LEFT JOIN mydb.attributes a ON a.id = m.attribute_id
             WHERE $1::int IS NULL OR m.attribute_id = $1
             ORDER BY m.created_at DESC, m.id DESC
            """,
            attribute_id,
        )
        return [dict(r) for r in rows]


async def _with_companies(conn: asyncpg.Connection, product_ids: list[int]) -> list[tuple[int, int]]:
    rows = await conn.fetch(
        """
        SELECT pg.company_id, p.id
          FROM mydb.products p
          JOIN mydb.productgroup pg ON pg.id = p.group_id
         WHERE p.id = ANY($1::int[])
         ORDER BY p.id
        """,
        product_ids,
    )
    return [(r["company_id"], r["id"]) for r in rows]


async def _apply(
    conn: asyncpg.Connection,
    source: asyncpg.Record,
    target: asyncpg.Record,
    factor: Decimal,
    source_unit: str | None,
) -> tuple[list[tuple[int, int]], dict]:
    """Перевести значения и связи товаров с характеристики поставщика на нашу.

    Значение, которое не пересчиталось («45-60» при множителе 10), остаётся на
    характеристике поставщика, и тогда она не удаляется. Возвращает затронутые
    товары и запись для отмены.
    """
    values = await conn.fetch(
        _CONVERTED_SQL, source["id"], target["value_type"] == "number", factor, source_unit or None
    )
    movable = [v for v in values if v["value"] is not None]
    # Та же дорога, что у записи: соответствия значений, канон, разбор наборов.
    resolved = await _resolve_value_ids(conn, [(target["id"], v["value"]) for v in movable])

    src_ids = [v["id"] for v in movable]
    links: dict[int, list[list]] = {vid: [] for vid in src_ids}
    for r in await conn.fetch(
        """
        SELECT attribute_value_id, product_id, sort_order, source
          FROM mydb.product_attributes
         WHERE attribute_value_id = ANY($1::int[])
         ORDER BY attribute_value_id, product_id
        """,
        src_ids,
    ):
        links[r["attribute_value_id"]].append([r["product_id"], r["sort_order"], r["source"]])

    pair_src: list[int] = []
    pair_dst: list[int] = []
    for v in movable:
        # Пустой список — соответствие значений решило «не значение»: связь
        # просто исчезает.
        for dst in resolved[(target["id"], v["value"])]:
            pair_src.append(v["id"])
            pair_dst.append(dst)
    # Товар получает наше значение на месте значения поставщика, с его порядком
    # и источником. Если оно у товара уже стоит — связь остаётся одна.
    added = await conn.fetch(
        """
        INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order, source)
        SELECT DISTINCT ON (pa.product_id, t.dst) pa.product_id, t.dst, pa.sort_order, pa.source
          FROM unnest($1::int[], $2::int[]) AS t(src, dst)
          JOIN mydb.product_attributes pa ON pa.attribute_value_id = t.src
         ORDER BY pa.product_id, t.dst, pa.sort_order
        ON CONFLICT (product_id, attribute_value_id) DO NOTHING
        RETURNING product_id, attribute_value_id
        """,
        pair_src, pair_dst,
    )
    gone = await conn.fetch(
        "DELETE FROM mydb.product_attributes WHERE attribute_value_id = ANY($1::int[]) RETURNING product_id",
        src_ids,
    )
    await conn.execute("DELETE FROM mydb.attribute_values WHERE id = ANY($1::int[])", src_ids)

    # Оси вариаций групп: ось по имени поставщика становится осью по нашей.
    group_ids = [
        r["productgroup_id"]
        for r in await conn.fetch(
            "SELECT productgroup_id FROM mydb.productgroup_variation_attributes WHERE attribute_id = $1",
            source["id"],
        )
    ]
    group_added = [
        r["productgroup_id"]
        for r in await conn.fetch(
            """
            INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id)
            SELECT unnest($1::int[]), $2::int
            ON CONFLICT DO NOTHING
            RETURNING productgroup_id
            """,
            group_ids, target["id"],
        )
    ]
    await conn.execute(
        "DELETE FROM mydb.productgroup_variation_attributes WHERE attribute_id = $1", source["id"]
    )

    if len(movable) == len(values):
        # Решения по значениям этой характеристики уходят с ней (ON DELETE
        # CASCADE): её значения теперь разбираются под нашей.
        await conn.execute("DELETE FROM mydb.attributes WHERE id = $1", source["id"])

    undo = {
        "attribute": dict(source),
        "target_id": target["id"],
        "values": [
            {
                "display_value": v["display_value"],
                "color_hex": v["color_hex"],
                "base_color_id": v["base_color_id"],
                "numeric_value": str(v["numeric_value"]) if v["numeric_value"] is not None else None,
                "sort_order": v["sort_order"],
                "is_canonical": v["is_canonical"],
                "links": links[v["id"]],
            }
            for v in movable
        ],
        "added": [[r["product_id"], r["attribute_value_id"]] for r in added],
        "productgroup_ids": group_ids,
        "productgroup_added": group_added,
    }
    touched = await _with_companies(conn, sorted({r["product_id"] for r in gone}))
    return touched, undo
