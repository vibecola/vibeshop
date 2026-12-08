"""Словарь работ мастеров и прайс мастера — запросы."""
import asyncpg

from app.exceptions import ValidationError
from app.utils.logging import get_logger

logger = get_logger("repositories.master_works")

# Работа ищется по названию и по алиасам одним и тем же ключом сравнения
# (mydb.attr_value_key): регистр, лишние пробелы и ё/е не различаются. Канон
# впереди сырой строки — совпавший алиас канона важнее чужой формулировки.
_RESOLVE_SQL = """
    SELECT mw.id
    FROM mydb.master_works mw
    WHERE mw.specialization_id = $1
      AND (
          mydb.attr_value_key(mw.name) = mydb.attr_value_key($2)
          OR EXISTS (
              SELECT 1 FROM unnest(mw.aliases) AS a
              WHERE mydb.attr_value_key(a) = mydb.attr_value_key($2)
          )
      )
    ORDER BY mw.is_canonical DESC, mw.id
    LIMIT 1
"""

_INSERT_RAW_SQL = """
    INSERT INTO mydb.master_works
        (specialization_id, name, unit, is_canonical, suggested_by_specialist_id)
    VALUES ($1, $2, $3, false, $4)
    ON CONFLICT (specialization_id, mydb.attr_value_key(name))
        DO UPDATE SET updated_at = now()
    RETURNING id
"""


class MasterWorksRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_specialist_works(self, specialist_id: int) -> list[dict]:
        """Строки прайса мастера с данными работы, в его порядке.

        Только по специализациям, которые у мастера есть сейчас: снял
        специализацию — её работы с профиля уходят, но строки остаются и
        вернутся вместе с ней.
        """
        rows = await self.pool.fetch(
            """
            SELECT
                sw.work_id, sw.price_from, sw.price_to, sw.position,
                mw.name, mw.unit, mw.is_canonical,
                mw.typical_price_from, mw.typical_price_to,
                mw.specialization_id
            FROM mydb.specialist_works sw
            JOIN mydb.master_works mw ON mw.id = sw.work_id
            JOIN mydb.specialist_specializations ss
              ON ss.specialist_id = sw.specialist_id
             AND ss.specialization_id = mw.specialization_id
            WHERE sw.specialist_id = $1
            ORDER BY sw.position, sw.id
            """,
            specialist_id,
        )
        return [dict(row) for row in rows]

    async def list_specializations(self, specialist_id: int) -> list[dict]:
        """Специализации мастера — группы прайса, в порядке их названий."""
        rows = await self.pool.fetch(
            """
            SELECT sp.id, sp.name
            FROM mydb.specialist_specializations ss
            JOIN mydb.specializations sp ON sp.id = ss.specialization_id
            WHERE ss.specialist_id = $1
            ORDER BY sp.name
            """,
            specialist_id,
        )
        return [dict(row) for row in rows]

    async def suggest(self, specialization_id: int, query: str, limit: int = 10) -> list[dict]:
        """Подсказки из канона по началу слова в названии или алиасе.

        Postgres, не Typesense: словарь — сотни строк, и отдельная коллекция
        ради них была бы ещё одним местом, которое надо держать в синхроне.
        """
        like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = await self.pool.fetch(
            """
            SELECT mw.id AS work_id, mw.name, mw.unit,
                   mw.typical_price_from, mw.typical_price_to
            FROM mydb.master_works mw
            WHERE mw.specialization_id = $1
              AND mw.is_canonical
              AND (
                  $2 = '%%'
                  OR mydb.attr_value_key(mw.name) LIKE mydb.attr_value_key($2)
                  OR EXISTS (
                      SELECT 1 FROM unnest(mw.aliases) AS a
                      WHERE mydb.attr_value_key(a) LIKE mydb.attr_value_key($2)
                  )
              )
            ORDER BY mw.sort_order, mw.name
            LIMIT $3
            """,
            specialization_id,
            like,
            limit,
        )
        return [dict(row) for row in rows]

    async def replace_specialist_works(self, specialist_id: int, items: list[dict]) -> int:
        """Заменить прайс мастера целиком. Возвращает число строк.

        Одна транзакция: резолв своих названий, проверка ссылок, замена строк
        и уборка сырых записей словаря, на которые больше никто не ссылается —
        иначе очередь админа копила бы строки, которые никому не нужны.
        """
        async with self.pool.acquire() as conn, conn.transaction():
            owned = {
                row["specialization_id"]
                for row in await conn.fetch(
                    "SELECT specialization_id FROM mydb.specialist_specializations WHERE specialist_id = $1",
                    specialist_id,
                )
            }
            resolved: list[tuple[int, int | None, int | None]] = []
            seen: set[int] = set()
            for item in items:
                specialization_id = item["specialization_id"]
                if specialization_id not in owned:
                    raise ValidationError("Сначала добавьте эту специализацию в профиль")

                if item.get("work_id") is not None:
                    work_id = await conn.fetchval(
                        "SELECT id FROM mydb.master_works WHERE id = $1 AND specialization_id = $2",
                        item["work_id"],
                        specialization_id,
                    )
                    if work_id is None:
                        raise ValidationError("Работа не из этой специализации")
                else:
                    work_id = await conn.fetchval(_RESOLVE_SQL, specialization_id, item["name"])
                    if work_id is None:
                        work_id = await conn.fetchval(
                            _INSERT_RAW_SQL,
                            specialization_id,
                            item["name"],
                            item.get("unit") or "object",
                            specialist_id,
                        )

                if work_id in seen:
                    raise ValidationError("Одна и та же работа указана дважды")
                seen.add(work_id)
                resolved.append((work_id, item.get("price_from"), item.get("price_to")))

            await conn.execute(
                "DELETE FROM mydb.specialist_works WHERE specialist_id = $1", specialist_id
            )
            if resolved:
                await conn.executemany(
                    """
                    INSERT INTO mydb.specialist_works
                        (specialist_id, work_id, price_from, price_to, position)
                    VALUES ($1, $2, $3, $4, $5)
                    """,
                    [
                        (specialist_id, work_id, price_from, price_to, position)
                        for position, (work_id, price_from, price_to) in enumerate(resolved)
                    ],
                )
            await conn.execute(
                """
                DELETE FROM mydb.master_works mw
                WHERE NOT mw.is_canonical
                  AND NOT EXISTS (
                      SELECT 1 FROM mydb.specialist_works sw WHERE sw.work_id = mw.id
                  )
                """
            )
            return len(resolved)


_ADMIN_WORK_SQL = """
    SELECT
        mw.id, mw.specialization_id, mw.name, mw.unit, mw.aliases, mw.is_canonical,
        mw.typical_price_from, mw.typical_price_to, mw.sort_order,
        (SELECT COUNT(*) FROM mydb.specialist_works sw WHERE sw.work_id = mw.id) AS masters_count,
        (SELECT s.full_name FROM mydb.specialists s WHERE s.id = mw.suggested_by_specialist_id)
            AS suggested_by_name
    FROM mydb.master_works mw
"""

# Занято ли название: совпадает по ключу с названием или алиасом ДРУГОЙ работы
# той же специализации. Алиас и название живут в одном пространстве: «кафель»
# не может быть и отдельной работой, и алиасом «Плитки на стены» — резолв
# прайса выбрал бы одну из двух наугад.
_KEY_TAKEN_SQL = """
    SELECT mw.id, mw.name
    FROM mydb.master_works mw
    WHERE mw.specialization_id = $1
      AND mw.id <> $3
      AND (
          mydb.attr_value_key(mw.name) = ANY(SELECT mydb.attr_value_key(k) FROM unnest($2::text[]) AS k)
          OR EXISTS (
              SELECT 1 FROM unnest(mw.aliases) AS a
              WHERE mydb.attr_value_key(a) = ANY(SELECT mydb.attr_value_key(k) FROM unnest($2::text[]) AS k)
          )
      )
    ORDER BY mw.is_canonical DESC, mw.id
    LIMIT 1
"""

# Колонки, которые принимает правка. Имена идут в текст запроса, поэтому
# список закрыт здесь, а не выводится из того, что прислали.
_UPDATABLE = frozenset({
    "specialization_id", "name", "unit", "aliases", "is_canonical",
    "typical_price_from", "typical_price_to", "sort_order",
})


class MasterWorksAdminRepository:
    """Словарь работ со стороны админа: правка канона и разбор формулировок мастеров."""

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_works(self) -> list[dict]:
        rows = await self.pool.fetch(
            _ADMIN_WORK_SQL + " ORDER BY mw.specialization_id, mw.sort_order, mw.name"
        )
        return [dict(row) for row in rows]

    async def list_master_specializations(self) -> list[dict]:
        rows = await self.pool.fetch(
            "SELECT id, name FROM mydb.specializations WHERE role = 'master' ORDER BY name"
        )
        return [dict(row) for row in rows]

    async def get_work(self, work_id: int) -> dict | None:
        row = await self.pool.fetchrow(_ADMIN_WORK_SQL + " WHERE mw.id = $1", work_id)
        return dict(row) if row else None

    async def is_master_specialization(self, specialization_id: int) -> bool:
        return bool(
            await self.pool.fetchval(
                "SELECT 1 FROM mydb.specializations WHERE id = $1 AND role = 'master'",
                specialization_id,
            )
        )

    async def key_taken(self, specialization_id: int, keys: list[str], except_id: int = 0) -> dict | None:
        """Работа, которая уже занимает одно из названий (своим именем или алиасом)."""
        if not keys:
            return None
        row = await self.pool.fetchrow(_KEY_TAKEN_SQL, specialization_id, keys, except_id)
        return dict(row) if row else None

    async def specialist_ids(self, work_id: int) -> list[int]:
        rows = await self.pool.fetch(
            "SELECT specialist_id FROM mydb.specialist_works WHERE work_id = $1", work_id
        )
        return [row["specialist_id"] for row in rows]

    async def create_work(self, fields: dict) -> int:
        return await self.pool.fetchval(
            """
            INSERT INTO mydb.master_works
                (specialization_id, name, unit, aliases, is_canonical,
                 typical_price_from, typical_price_to, sort_order)
            VALUES ($1, $2, $3, $4, true, $5, $6, $7)
            RETURNING id
            """,
            fields["specialization_id"],
            fields["name"],
            fields["unit"],
            fields["aliases"],
            fields["typical_price_from"],
            fields["typical_price_to"],
            fields["sort_order"],
        )

    async def update_work(self, work_id: int, fields: dict) -> None:
        columns = [column for column in fields if column in _UPDATABLE]
        if not columns:
            return
        assignments = ", ".join(f"{column} = ${index + 2}" for index, column in enumerate(columns))
        await self.pool.execute(
            f"UPDATE mydb.master_works SET {assignments}, updated_at = now() WHERE id = $1",
            work_id,
            *(fields[column] for column in columns),
        )

    async def delete_work(self, work_id: int) -> list[int]:
        """Удалить работу вместе со строками прайсов. Возвращает id задетых мастеров."""
        async with self.pool.acquire() as conn, conn.transaction():
            affected = [
                row["specialist_id"]
                for row in await conn.fetch(
                    "SELECT specialist_id FROM mydb.specialist_works WHERE work_id = $1", work_id
                )
            ]
            await conn.execute("DELETE FROM mydb.master_works WHERE id = $1", work_id)
            return affected

    async def merge_work(self, source_id: int, target_id: int, aliases: list[str]) -> list[int]:
        """Свести `source` к `target`: прайсы переезжают, источник удаляется.

        У мастера, который уже держит целевую работу, строка источника просто
        уходит — цена целевой остаётся: её он ставил осознанно, под работу
        словаря. Остальным строка перевешивается с ценой и местом в прайсе.
        """
        async with self.pool.acquire() as conn, conn.transaction():
            affected = [
                row["specialist_id"]
                for row in await conn.fetch(
                    "SELECT specialist_id FROM mydb.specialist_works WHERE work_id = $1", source_id
                )
            ]
            await conn.execute(
                """
                DELETE FROM mydb.specialist_works sw
                WHERE sw.work_id = $1
                  AND EXISTS (
                      SELECT 1 FROM mydb.specialist_works other
                      WHERE other.specialist_id = sw.specialist_id AND other.work_id = $2
                  )
                """,
                source_id,
                target_id,
            )
            await conn.execute(
                "UPDATE mydb.specialist_works SET work_id = $2, updated_at = now() WHERE work_id = $1",
                source_id,
                target_id,
            )
            await conn.execute(
                "UPDATE mydb.master_works SET aliases = $2, updated_at = now() WHERE id = $1",
                target_id,
                aliases,
            )
            await conn.execute("DELETE FROM mydb.master_works WHERE id = $1", source_id)
            return affected
