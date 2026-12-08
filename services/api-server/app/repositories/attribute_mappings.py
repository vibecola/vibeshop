"""Соответствия значений характеристик: решение и применение задним числом (NEC-591).

Решение о сыром написании («краасный», «Любой», «Хром;белый») принимается
один раз и сразу применяется к товарам, у которых оно стоит: связи
перевешиваются на канон, сырая строка справочника удаляется. Дальше то же
решение применяет сама запись значения (`repositories/products._resolve_value_ids`),
поэтому следующий фид написание не вернёт.

Методы работают на переданном соединении: транзакцию держит сервис.
Дизайн: docs/plans/2026-09-23-attribute-value-normalization-design.md.
"""

import asyncpg

ACTIONS = ("map", "not_value", "skip")

# Запись значений и решение по значению не должны пересекаться. Импорт разрешил
# «краасный» в сырой id и ещё не записал связь, а решение уже удалило эту строку
# — вставка связи падает на внешнем ключе, и пакет целиком помечается ошибкой;
# или два процесса упираются друг в друга. Поэтому запись значений (импорт,
# кабинет) держит этот замок разделяемо до конца своей транзакции — друг другу
# записи не мешают, — а решение берёт его исключительно: ждёт, пока идущие
# записи допишут, а новые ждут решение и уже видят соответствие. Решение —
# миллисекунды, пакет импорта — секунды; ждать приходится решению.
VALUE_WRITES_LOCK = 591_000_001


async def lock_for_value_writes(conn: asyncpg.Connection) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock_shared($1)", VALUE_WRITES_LOCK)


async def lock_for_decision(conn: asyncpg.Connection) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock($1)", VALUE_WRITES_LOCK)


class AttributeMappingRepository:
    @staticmethod
    async def decide(
        conn: asyncpg.Connection,
        value_id: int,
        action: str,
        canonical_value_ids: list[int],
        decided_by: str,
    ) -> list[tuple[int, int]]:
        """Записать решение по значению и применить его к товарам.

        Возвращает затронутые товары как `(company_id, product_id)` — для
        пересинка в поиске. `skip` товары не трогает: решает человек.
        Ошибки ввода — `ValueError` (400), нет значения — `LookupError` (404).
        """
        if action not in ACTIONS:
            raise ValueError(f"Неизвестное действие «{action}»")
        await lock_for_decision(conn)
        value = await conn.fetchrow(
            "SELECT id, attribute_id, display_value, is_canonical FROM mydb.attribute_values"
            " WHERE id = $1 FOR UPDATE",
            value_id,
        )
        if value is None:
            raise LookupError("Значение не найдено")
        if value["is_canonical"]:
            # Решают по написаниям, а не по канону: `not_value` по «Красному»
            # удалил бы его у тысяч товаров вместе со всеми соответствиями, что
            # на него указывают. Сначала убрать из канона — это видно и обратимо.
            raise ValueError("Значение уже в каноне: сначала уберите его из канона")

        targets = list(dict.fromkeys(canonical_value_ids)) if action == "map" else []
        if action == "map":
            if not targets:
                raise ValueError("Укажите, к каким значениям свести")
            if value_id in targets:
                raise ValueError("Нельзя свести значение к самому себе")
            canonical = await conn.fetchval(
                "SELECT count(*) FROM mydb.attribute_values WHERE id = ANY($1::int[]) AND is_canonical",
                targets,
            )
            if canonical != len(targets):
                raise ValueError("Значение не из канона")

        touched: list[tuple[int, int]] = []
        if action in ("map", "not_value"):
            if targets:
                # Товар получает канон на месте сырого значения, с его порядком
                # и его источником: дописанное нейронкой остаётся дописанным.
                # Если канон у товара уже стоит — связь остаётся одна.
                await conn.execute(
                    """
                    INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order, source)
                    SELECT pa.product_id, t.id, pa.sort_order, pa.source
                      FROM mydb.product_attributes pa
                     CROSS JOIN unnest($2::int[]) AS t(id)
                     WHERE pa.attribute_value_id = $1
                    ON CONFLICT (product_id, attribute_value_id) DO NOTHING
                    """,
                    value_id, targets,
                )
            rows = await conn.fetch(
                """
                WITH gone AS (
                    DELETE FROM mydb.product_attributes
                     WHERE attribute_value_id = $1
                 RETURNING product_id
                )
                SELECT pg.company_id, g.product_id
                  FROM gone g
                  JOIN mydb.products p ON p.id = g.product_id
                  JOIN mydb.productgroup pg ON pg.id = p.group_id
                 ORDER BY g.product_id
                """,
                value_id,
            )
            touched = [(r["company_id"], r["product_id"]) for r in rows]
            # Товаров на сырой строке больше нет, а следующее такое же написание
            # разрешит соответствие — строка справочника не нужна.
            await conn.execute("DELETE FROM mydb.attribute_values WHERE id = $1", value_id)

        await conn.execute(
            """
            INSERT INTO mydb.attribute_value_mappings
                   (attribute_id, raw_key, action, canonical_value_ids, decided_by, product_ids)
            VALUES ($1, mydb.attr_value_key($2), $3, $4::int[], $5, $6::int[])
            ON CONFLICT (attribute_id, raw_key) DO UPDATE
               SET action = EXCLUDED.action,
                   canonical_value_ids = EXCLUDED.canonical_value_ids,
                   decided_by = EXCLUDED.decided_by,
                   product_ids = EXCLUDED.product_ids,
                   created_at = now()
            """,
            value["attribute_id"], value["display_value"], action, targets, decided_by,
            [p for _, p in touched],
        )
        return touched

    @staticmethod
    async def queue(
        conn: asyncpg.Connection,
        *,
        include_skipped: bool,
        attribute_id: int | None,
        limit: int,
        offset: int,
    ) -> list[dict]:
        """Неразобранные значения важных характеристик, по убыванию числа товаров.

        Важная — стоящая в наборе хоть одной категории: остальные сотни
        характеристик поставщиков в разбор не идут. Неразобранное — не канон,
        есть живые товары, нет решения. `skip` («нейронка не уверена») видит
        только человек: нейронке его повторно не показывают.
        """
        rows = await conn.fetch(
            """
            WITH important AS (
                SELECT DISTINCT attribute_id FROM mydb.category_attributes
            ), usage AS (
                SELECT av.id, av.attribute_id, av.display_value,
                       count(DISTINCT p.id)::int AS product_count
                  FROM mydb.attribute_values av
                  JOIN important i ON i.attribute_id = av.attribute_id
                  JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
                  JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
                 WHERE NOT av.is_canonical
                   AND ($1::int IS NULL OR av.attribute_id = $1)
                 GROUP BY av.id
            )
            SELECT u.id AS value_id, u.attribute_id, u.display_value, u.product_count,
                   (m.action = 'skip') IS TRUE AS skipped
              FROM usage u
              LEFT JOIN mydb.attribute_value_mappings m
                     ON m.attribute_id = u.attribute_id
                    AND m.raw_key = mydb.attr_value_key(u.display_value)
             WHERE $2 OR m.action IS DISTINCT FROM 'skip'
             ORDER BY u.product_count DESC, u.id
             LIMIT $3 OFFSET $4
            """,
            attribute_id, include_skipped, limit, offset,
        )
        if not rows:
            return []
        value_ids = [r["value_id"] for r in rows]
        attribute_ids = sorted({r["attribute_id"] for r in rows})

        attributes = {
            r["id"]: {
                "id": r["id"], "name": r["name"], "kind": r["value_type"], "unit": r["unit"],
                "is_multi": r["value_type"] in ("enum", "color"),
            }
            for r in await conn.fetch(
                "SELECT id, name, value_type, unit FROM mydb.attributes WHERE id = ANY($1::int[])",
                attribute_ids,
            )
        }
        canon: dict[int, list[dict]] = {aid: [] for aid in attribute_ids}
        for r in await conn.fetch(
            """
            SELECT attribute_id, id, display_value FROM mydb.attribute_values
             WHERE attribute_id = ANY($1::int[]) AND is_canonical
             ORDER BY attribute_id, display_value
            """,
            attribute_ids,
        ):
            canon[r["attribute_id"]].append({"id": r["id"], "display_value": r["display_value"]})
        examples: dict[int, list[dict]] = {vid: [] for vid in value_ids}
        for r in await conn.fetch(
            """
            SELECT value_id, product_id, name, category FROM (
                SELECT pa.attribute_value_id AS value_id, p.id AS product_id, p.name,
                       c.name AS category,
                       row_number() OVER (PARTITION BY pa.attribute_value_id ORDER BY p.id) AS rn
                  FROM mydb.product_attributes pa
                  JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
                  JOIN mydb.productgroup pg ON pg.id = p.group_id
                  LEFT JOIN mydb.categories c ON c.id = pg.category_id
                 WHERE pa.attribute_value_id = ANY($1::int[])
            ) x
             WHERE rn <= 3
             ORDER BY value_id, product_id
            """,
            value_ids,
        ):
            examples[r["value_id"]].append(
                {"product_id": r["product_id"], "name": r["name"], "category": r["category"]}
            )

        return [
            {
                "value_id": r["value_id"],
                "display_value": r["display_value"],
                "product_count": r["product_count"],
                "skipped": r["skipped"],
                "attribute": attributes[r["attribute_id"]],
                "canon": canon[r["attribute_id"]],
                "examples": examples[r["value_id"]],
            }
            for r in rows
        ]

    @staticmethod
    async def mappings_for(conn: asyncpg.Connection, attribute_id: int) -> list[dict]:
        """Решения, касающиеся характеристики: её собственные написания и те, что
        сводятся в её канон из других характеристик («Колеруется…» у Цвета →
        «Колеровка: Да» — видно у «Колеровки»)."""
        rows = await conn.fetch(
            """
            SELECT id, raw_key, action, canonical_value_ids, decided_by,
                   cardinality(product_ids) AS product_count, created_at
              FROM mydb.attribute_value_mappings
             WHERE attribute_id = $1
                OR canonical_value_ids && (
                       SELECT coalesce(array_agg(id), '{}') FROM mydb.attribute_values
                        WHERE attribute_id = $1 AND is_canonical)
             ORDER BY created_at DESC, id DESC
            """,
            attribute_id,
        )
        return [dict(r) | {"canonical_value_ids": list(r["canonical_value_ids"])} for r in rows]
