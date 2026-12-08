
import json

import asyncpg

from app.exceptions import (
    CategoryCyclicReference,
    CategoryExists,
    CategoryHasProducts,
    CategoryMergeConflict,
)
from app.models import CategoryCreate, CategoryUpdate
from app.utils.logging import get_logger
from app.utils.slug import generate_unique_slug

logger = get_logger("repositories.categories")


def _decode_jsonb(value, default=None):
    """jsonb из агрегата: строкой или уже разобранным.

    Пул приложения регистрирует декодер `jsonb` (`app/database.py::init_db`), и
    оттуда `jsonb_agg` приезжает готовым списком. Пул без кодека — скрипт,
    проверка, чужой процесс — отдаёт ту же колонку строкой. Соседние методы в
    этом файле проверяют тип по той же причине.
    """
    if value is None:
        return [] if default is None else default
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return value


def _plural_products(count: int) -> str:
    if 11 <= count % 100 <= 14:
        return "товаров"
    last = count % 10
    if last == 1:
        return "товар"
    if last in (2, 3, 4):
        return "товара"
    return "товаров"


def _merge_not_active_message(merge_id: int, status: str) -> str:
    """Отказ по неактивному объединению говорит, в каком оно состоянии."""
    return f"Объединение id={merge_id} уже откачено (статус {status})"


_MERGE_DEADLOCK_MESSAGE = (
    "Объединение не прошло: в этот момент шло встречное объединение по тем же "
    "категориям. Повторите операцию."
)

# Снимок источника воссоздаётся как строка таблицы: недостающий ключ становится
# NULL, потому что база для jsonb_populate_record — NULL-запись, и умолчания
# колонок не применяются. Значит любая NOT NULL-колонка, появившаяся в
# categories после объединения, роняет откат нарушением ограничения из глубины
# asyncpg. Миграции forward-only, а откат обещан бессрочный, поэтому недостача
# проверяется заранее, одним запросом на все три таблицы, и называется словами.
_SNAPSHOT_FIT_SQL = """
    SELECT string_agg(x.tbl || ': ' || x.missing, '; ' ORDER BY x.tbl)
    FROM (
        SELECT t.tbl,
               string_agg(a.attname, ', ' ORDER BY a.attnum) AS missing
        FROM mydb.category_merges m
        CROSS JOIN LATERAL (VALUES
            ('mydb.categories',
             ARRAY(SELECT jsonb_object_keys(m.source_snapshot))),
            ('mydb.room_categories',
             ARRAY(SELECT DISTINCT jsonb_object_keys(e)
                   FROM jsonb_array_elements(m.source_rooms) e)),
            ('mydb.category_attributes',
             ARRAY(SELECT DISTINCT jsonb_object_keys(e)
                   FROM jsonb_array_elements(m.source_attributes) e))
        ) AS t(tbl, keys)
        JOIN pg_attribute a ON a.attrelid = t.tbl::regclass
        WHERE m.id = $1
          AND cardinality(t.keys) > 0
          AND a.attnum > 0
          AND NOT a.attisdropped
          AND a.attnotnull
          AND NOT (a.attname = ANY(t.keys))
        GROUP BY t.tbl
    ) x
"""


def _name_taken_message(requested: str, holder: dict) -> str:
    """Отказ по имени называет держателя, а не только само имя.

    Раньше сервер отвечал «Имя 'Клей' уже используется». Держателем при этом
    бывает строка, которой в дереве не видно: ожидающее предложение чужой
    компании. Найти её человеку было нечем, и отказ обходили строчной буквой.
    """
    if holder.get("is_verified"):
        where = f'категорией «{holder["name"]}» (id {holder["id"]})'
        hint = "Найдите её в дереве каталога."
    else:
        company = holder.get("company_name") or "неизвестной компании"
        where = f'предложением «{holder["name"]}» от компании «{company}» (id {holder["id"]})'
        hint = "Найдёте его во вкладке «Предложенные»."

    parts = [f"Имя «{requested}» уже занято {where}.", hint]
    if holder["name"] != requested:
        parts.append("Регистр букв не различается.")
    return " ".join(parts)


class CategoryRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # --- Проверки перед записью ---

    async def _find_name_holder(
        self, conn: asyncpg.Connection, name: str, exclude_id: int | None = None
    ) -> dict | None:
        """Видимая строка, которая уже носит это имя.

        Условия повторяют уникальный индекс `uq_categories_name_lower`
        (миграции 167 и 169): вся таблица, без учёта регистра. Разойтись им
        нельзя, иначе проверка обещает одно, а база делает другое.

        Индекс остаётся защитой от гонки: между этой проверкой и вставкой имя
        может занять соседний запрос.
        """
        row = await conn.fetchrow(
            """
            SELECT c.id, c.name, c.is_verified, c.suggested_by_company_id,
                   comp.name AS company_name
            FROM mydb.categories c
            LEFT JOIN mydb.companies comp ON comp.id = c.suggested_by_company_id
            WHERE lower(c.name) = lower($1)
              AND ($2::int IS NULL OR c.id <> $2)
            LIMIT 1
            """,
            name, exclude_id,
        )
        return dict(row) if row else None

    async def count_live_products(self, category_id: int) -> int:
        """Товары, которые держат категорию: не удалённые мягко.

        Ровно то, что считает триггер `prevent_hard_delete_category` после
        миграции 167. Счётчик в дереве считает уже, только опубликованные,
        поэтому число отсюда бывает больше показанного на экране.
        """
        count = await self.pool.fetchval(
            """
            SELECT count(*)
            FROM mydb.productgroup pg
            JOIN mydb.products p ON p.group_id = pg.id
            WHERE pg.category_id = $1
              AND p.deleted_at IS NULL
            """,
            category_id,
        )
        return count or 0

    # --- Create ---
    async def create(self, category: CategoryCreate, actor: str = "service") -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if category.parent_id is not None:
                    parent_exists = await conn.fetchval(
                        "SELECT id FROM mydb.categories WHERE id = $1",
                        category.parent_id
                    )
                    if not parent_exists:
                        raise CategoryCyclicReference(f"Родительская категория с id={category.parent_id} не существует")

                holder = await self._find_name_holder(conn, category.name)
                if holder:
                    raise CategoryExists(_name_taken_message(category.name, holder))

                slug = await generate_unique_slug(conn, "categories", category.name)

                query = """
                    INSERT INTO mydb.categories (name, slug, parent_id, sort_order, image_url, icon)
                    VALUES ($1, $2, $3, $4, '', $5)
                    RETURNING *
                """
                try:
                    row = await conn.fetchrow(query, category.name, slug, category.parent_id,
                                             category.sort_order, category.icon)
                except asyncpg.UniqueViolationError as e:
                    if 'slug' in str(e):
                        raise CategoryExists(f"Slug '{slug}' уже используется")
                    elif 'name' in str(e):
                        raise CategoryExists(f"Имя '{category.name}' уже используется")
                    raise CategoryExists("Категория с такими параметрами уже существует")

                result = dict(row)
                await self._log_audit(
                    conn, action="create", category_id=result["id"],
                    category_name=result["name"], actor=actor,
                    details={"parent_id": category.parent_id},
                )
                return result

    # --- Read ---
    async def get_all(self, verified_only: bool = True) -> list[asyncpg.Record]:
        """Получить все категории одним списком (без пагинации).
        При verified_only=True возвращает только верифицированные."""
        if verified_only:
            query = (
                "SELECT * FROM mydb.categories "
                "WHERE is_verified = TRUE ORDER BY sort_order, id"
            )
        else:
            query = "SELECT * FROM mydb.categories ORDER BY sort_order, id"
        return await self.pool.fetch(query)

    async def get_product_counts(self) -> dict[int, int]:
        """Количество опубликованных товаров для каждой категории."""
        query = """
            SELECT pg.category_id, COUNT(p.id)::int AS cnt
            FROM mydb.products p
            JOIN mydb.productgroup pg ON p.group_id = pg.id
            WHERE p.is_published = TRUE
              AND p.deleted_at IS NULL
            GROUP BY pg.category_id
        """
        rows = await self.pool.fetch(query)
        return {r['category_id']: r['cnt'] for r in rows}

    async def get_live_product_counts(self) -> dict[int, int]:
        """Товары, которые держат категорию: живые, публикация не важна.

        Отличается от `get_product_counts` ровно отсутствием `is_published`.
        Это набор, который считает триггер `prevent_hard_delete_category`, то
        есть тот, из-за которого удаление отказывает. Витринное число меньше, и
        категория со снятыми с публикации товарами показывала «0 тов.» при
        отказе сервера.
        """
        query = """
            SELECT pg.category_id, COUNT(p.id)::int AS cnt
            FROM mydb.products p
            JOIN mydb.productgroup pg ON p.group_id = pg.id
            WHERE p.deleted_at IS NULL
            GROUP BY pg.category_id
        """
        rows = await self.pool.fetch(query)
        return {r['category_id']: r['cnt'] for r in rows}

    async def get_by_id(self, category_id: int) -> dict | None:
        query = "SELECT * FROM mydb.categories WHERE id = $1"
        row = await self.pool.fetchrow(query, category_id)
        if not row:
            return None

        attributes = await self.get_attributes(category_id)
        result = dict(row)
        result['attributes'] = attributes
        return result

    async def get_merge_state(self, category_id: int) -> dict | None:
        """Есть ли категория, а если её удалило объединение — во что она превратилась.

        {"merged_into_id": None} — категория живая; {"merged_into_id": X} — её
        удалило объединение, и живая цель по цепочке активных объединений — X;
        None — такой категории нет и не было. Строк-надгробий нет (миграция 168),
        поэтому ответ собирает mydb.live_category_id по category_merges.
        Используется валидацией цели маппинга и переносом группы, где полный
        get_by_id с get_attributes избыточен.
        """
        row = await self.pool.fetchrow(
            """
            SELECT EXISTS (SELECT 1 FROM mydb.categories WHERE id = $1) AS present,
                   mydb.live_category_id($1) AS live_id
            """,
            category_id,
        )
        if row["present"]:
            return {"merged_into_id": None}
        if row["live_id"] is not None:
            return {"merged_into_id": row["live_id"]}
        return None

    async def get_children(self, parent_id: int) -> list[asyncpg.Record]:
        """Прямые верифицированные дочерние категории."""
        query = """
            SELECT id, name, parent_id, slug, sort_order, image_url, is_verified
            FROM mydb.categories
            WHERE parent_id = $1 AND is_verified = TRUE
            ORDER BY sort_order, id
        """
        return await self.pool.fetch(query, parent_id)

    async def get_attributes(self, category_id: int) -> list[asyncpg.Record]:
        query = """
            SELECT a.* 
            FROM mydb.attributes a
            JOIN mydb.category_attributes ca ON a.id = ca.attribute_id
            WHERE ca.category_id = $1
        """
        rows = await self.pool.fetch(query, category_id)
        return [dict(r) for r in rows]

    async def _get_attributes_by_conn(self, conn: asyncpg.Connection, category_id: int) -> list[dict]:
        """Получить атрибуты категории используя конкретное соединение (внутри транзакции)."""
        query = """
            SELECT a.* 
            FROM mydb.attributes a
            JOIN mydb.category_attributes ca ON a.id = ca.attribute_id
            WHERE ca.category_id = $1
        """
        rows = await conn.fetch(query, category_id)
        return [dict(r) for r in rows]

    async def get_filterable_attributes(self, category_id: int) -> list[dict]:
        """Получить фильтруемые атрибуты категории (включая родительские) со всеми значениями.

        Счётчик значений считается по `product_attributes` + `products` +
        `productgroup`: категория висит на группе, а не на товаре. До этого
        запрос звал `mydb.variant_attributes` и `mydb.product_variants` —
        имена, которых нет с миграций 035 и 057, — и упал бы на первом же
        вызове с нерейнджевым атрибутом. Ручки у метода сейчас нет
        (`/categories/{id}/filters` зовёт лёгкий `get_filter_config`), так что
        сломанные имена никого не роняли и заметить их было негде.
        """
        attrs_query = """
            WITH RECURSIVE category_chain AS (
                SELECT id, parent_id
                FROM mydb.categories
                WHERE id = $1

                UNION ALL

                SELECT c.id, c.parent_id
                FROM mydb.categories c
                JOIN category_chain cc ON c.id = cc.parent_id
            )
            SELECT DISTINCT a.id, a.name, a.value_type, a.unit, a.is_filterable, a.filter_type
            FROM category_chain cc
            JOIN mydb.category_attributes ca ON ca.category_id = cc.id
            JOIN mydb.attributes a ON a.id = ca.attribute_id
            WHERE a.is_filterable = true
            ORDER BY a.id
        """
        attributes = await self.pool.fetch(attrs_query, category_id)

        if not attributes:
            return []

        # Собираем ID атрибутов, для которых нужны значения (исключаем range, etc.)
        attr_ids_for_values = [
            a['id'] for a in attributes 
            if a['filter_type'] not in ('range', 'input') # Можно расширить список типов
        ]

        values_map: dict[int, list] = {}

        if attr_ids_for_values:
            # Считаем количество товаров (уникальных p.id) для каждого значения атрибута
            # только в рамках текущей категории
            values_query = """
                SELECT
                    av.id,
                    av.attribute_id,
                    av.display_value,
                    av.color_hex,
                    av.numeric_value,
                    COALESCE(counts.cnt, 0) as count
                FROM mydb.attribute_values av
                LEFT JOIN (
                    SELECT pa.attribute_value_id, COUNT(DISTINCT p.id) as cnt
                    FROM mydb.product_attributes pa
                    JOIN mydb.products p ON pa.product_id = p.id
                    JOIN mydb.productgroup pg ON pg.id = p.group_id
                    WHERE pg.category_id = $2
                      AND p.is_published = TRUE
                      AND p.deleted_at IS NULL
                    GROUP BY pa.attribute_value_id
                ) counts ON av.id = counts.attribute_value_id
                WHERE av.attribute_id = ANY($1)
                ORDER BY av.sort_order, av.id
            """
            values = await self.pool.fetch(values_query, attr_ids_for_values, category_id)
            
            # Группируем значения по attribute_id
            for v in values:
                values_map.setdefault(v['attribute_id'], []).append(dict(v))

        result = []
        for a in attributes:
            attr = dict(a)
            vals = values_map.get(a['id'], [])
            
            # Если это range/input, возможно, стоит отфильтровать значения с count=0,
            # чтобы не отдавать "пустые" варианты веса, которых нет в этой категории.
            # Но пока оставим как есть, унифицировано.
            attr['values'] = vals
            result.append(attr)

        return result

    async def get_filter_config(self, category_id: int) -> list[dict]:
        """Лёгкий метод: только конфиг фильтров без значений атрибутов.
        Рекурсивно включает атрибуты родительских категорий.
        """
        query = """
            WITH RECURSIVE category_chain AS (
                SELECT id, parent_id
                FROM mydb.categories
                WHERE id = $1

                UNION ALL

                SELECT c.id, c.parent_id
                FROM mydb.categories c
                JOIN category_chain cc ON c.id = cc.parent_id
            )
            SELECT DISTINCT a.id, a.name, a.value_type, a.unit, a.filter_type
            FROM category_chain cc
            JOIN mydb.category_attributes ca ON ca.category_id = cc.id
            JOIN mydb.attributes a ON a.id = ca.attribute_id
            WHERE a.is_filterable = true
            ORDER BY a.id
        """
        rows = await self.pool.fetch(query, category_id)
        return [dict(r) for r in rows]

    # --- Update ---
    async def update(self, category_id: int, category: CategoryUpdate, fields_set: set) -> dict | None:
        update_parent = 'parent_id' in fields_set
        if update_parent and category.parent_id is not None:
            await self._check_cyclic_reference(category_id, category.parent_id)

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                slug = None
                if category.name is not None:
                    # Своё же имя не конфликт: сохранение без переименования
                    # ругалось бы на саму редактируемую категорию.
                    holder = await self._find_name_holder(conn, category.name, category_id)
                    if holder:
                        raise CategoryExists(_name_taken_message(category.name, holder))
                    slug = await generate_unique_slug(conn, "categories", category.name)

                update_icon = 'icon' in fields_set
                query = """
                    UPDATE mydb.categories
                    SET name = COALESCE($1, name),
                        slug = COALESCE($2, slug),
                        parent_id = CASE WHEN $3 THEN $4 ELSE parent_id END,
                        sort_order = COALESCE($5, sort_order),
                        icon = CASE WHEN $7 THEN $8 ELSE icon END
                    WHERE id = $6
                    RETURNING *
                """
                try:
                    row = await conn.fetchrow(query, category.name, slug,
                                             update_parent, category.parent_id,
                                             category.sort_order, category_id,
                                             update_icon, category.icon)
                except asyncpg.UniqueViolationError as e:
                    if 'slug' in str(e):
                        raise CategoryExists(f"Slug '{slug}' уже используется")
                    elif 'name' in str(e):
                        raise CategoryExists(f"Имя '{category.name}' уже используется")
                    raise CategoryExists("Категория с такими параметрами уже существует")

                if not row:
                    return None

                return dict(row)

    # --- Delete ---
    async def delete(self, category_id: int, actor: str = "service"):
        """Удалить категорию, а при отказе сказать, сколько товаров мешает.

        Имя читается до транзакции, а счёт товаров идёт после неё: сорванный
        триггер оставляет транзакцию в аварийном состоянии, и второй запрос в
        ней уже не пройдёт.

        Ноль в счёте — это не ошибка, а случай «мешает потомок»: `parent_id`
        стоит с ON DELETE CASCADE, триггер срабатывает на дочерней строке и
        называет в тексте её. Тогда честнее отдать текст триггера как есть, чем
        сочинить своё число про эту категорию.
        """
        name = await self.pool.fetchval(
            "SELECT name FROM mydb.categories WHERE id = $1", category_id
        )
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    await conn.execute("DELETE FROM mydb.categories WHERE id = $1", category_id)
                    await self._log_audit(
                        conn, action="delete", category_id=category_id,
                        category_name=name, actor=actor, details=None,
                    )
        except asyncpg.exceptions.RaiseError as exc:
            blocked = await self.count_live_products(category_id)
            if blocked == 0:
                raise CategoryHasProducts(str(exc)) from exc
            raise CategoryHasProducts(
                f"Нельзя удалить категорию «{name}»: в ней {blocked} "
                f"{_plural_products(blocked)}. Перенесите их в другую категорию или удалите."
            ) from exc

    async def set_image_url(self, category_id: int, image_url: str | None, thumbnail_url: str | None = None) -> bool:
        """Установить или сбросить image_url и thumbnail_url категории."""
        query = "UPDATE mydb.categories SET image_url = $2, thumbnail_url = $3 WHERE id = $1 RETURNING id"
        row = await self.pool.fetchrow(query, category_id, image_url, thumbnail_url)
        return row is not None

    # --- Helpers ---
    async def _check_cyclic_reference(self, category_id: int, parent_id: int) -> None:
        """Проверяет, не создаст ли установка parent_id циклическую ссылку."""
        if category_id == parent_id:
            raise CategoryCyclicReference("Категория не может быть своим собственным родителем")

        # Проверяем, является ли category_id предком для parent_id
        # Если да, то parent_id нельзя делать родителем для category_id (будет цикл)
        query = """
            WITH RECURSIVE ancestors AS (
                SELECT id, parent_id 
                FROM mydb.categories 
                WHERE id = $1
                
                UNION ALL
                
                SELECT c.id, c.parent_id
                FROM mydb.categories c
                JOIN ancestors a ON c.id = a.parent_id
            )
            SELECT 1 FROM ancestors WHERE id = $2 LIMIT 1
        """
        
        is_ancestor = await self.pool.fetchval(query, parent_id, category_id)
        if is_ancestor:
            raise CategoryCyclicReference("Обнаружена циклическая ссылка в иерархии категорий")

    async def get_subtree_ids(self, category_id: int) -> list[int]:
        """Рекурсивный CTE — получить id категории и всех подкатегорий на любую глубину."""
        query = """
            WITH RECURSIVE cat_tree AS (
                SELECT id FROM mydb.categories WHERE id = $1
                UNION ALL
                SELECT c.id FROM mydb.categories c
                JOIN cat_tree ct ON c.parent_id = ct.id
            )
            SELECT id FROM cat_tree
        """
        rows = await self.pool.fetch(query, category_id)
        return [r['id'] for r in rows]

    async def reorder(self, items: list[dict]) -> None:
        """Обновить sort_order для списка категорий одной транзакцией."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for item in items:
                    await conn.execute(
                        "UPDATE mydb.categories SET sort_order = $1 WHERE id = $2",
                        item["sort_order"], item["id"],
                    )

    # --- Category Attributes ---
    async def add_attribute(self, category_id: int, attribute_id: int, sort_order: int = 0):
        """Связать категорию с атрибутом."""
        query = """
            INSERT INTO mydb.category_attributes (category_id, attribute_id, sort_order)
            VALUES ($1, $2, $3)
            ON CONFLICT (category_id, attribute_id) DO NOTHING
        """
        await self.pool.execute(query, category_id, attribute_id, sort_order)

    async def remove_attribute(self, category_id: int, attribute_id: int):
        """Удалить связь категории с атрибутом."""
        query = "DELETE FROM mydb.category_attributes WHERE category_id = $1 AND attribute_id = $2"
        await self.pool.execute(query, category_id, attribute_id)

    async def update_attribute_sorting(self, category_id: int, attribute_id: int, sort_order: int) -> bool:
        """Обновить порядок сортировки атрибута в категории. Возвращает True, если обновлено."""
        query = """
            UPDATE mydb.category_attributes
            SET sort_order = $3
            WHERE category_id = $1 AND attribute_id = $2
        """
        result = await self.pool.execute(query, category_id, attribute_id, sort_order)
        # result is like "UPDATE 1" or "UPDATE 0"
        return result != "UPDATE 0"

    async def set_attributes(self, category_id: int, bindings: list[dict]) -> None:
        """Заменить набор характеристик категории целиком.

        Набор — одно решение. Сохранять его по связке значит оставлять категорию
        в наполовину применённом состоянии, если половина запросов не долетела,
        поэтому здесь транзакция: либо новый набор целиком, либо старый.

        Связки, выпавшие из набора, удаляются. Значения товаров (product_attributes)
        это не трогает: характеристика перестала быть важной для полки, а не
        исчезла из каталога.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                ids = [b["attribute_id"] for b in bindings]
                if ids:
                    await conn.execute(
                        "DELETE FROM mydb.category_attributes "
                        "WHERE category_id = $1 AND attribute_id <> ALL($2::int[])",
                        category_id, ids,
                    )
                    await conn.executemany(
                        """
                        INSERT INTO mydb.category_attributes
                            (category_id, attribute_id, is_required, sort_order)
                        VALUES ($1, $2, $3, $4)
                        ON CONFLICT (category_id, attribute_id) DO UPDATE
                            SET is_required = EXCLUDED.is_required,
                                sort_order  = EXCLUDED.sort_order
                        """,
                        [
                            (category_id, b["attribute_id"], b["is_required"], b["sort_order"])
                            for b in bindings
                        ],
                    )
                else:
                    await conn.execute(
                        "DELETE FROM mydb.category_attributes WHERE category_id = $1",
                        category_id,
                    )

    # --- Спецификация характеристик (экран админки и выгрузка для нейронки) ---

    async def get_spec_tree(self) -> list[dict]:
        """Дерево категорий вместе с объявленным на каждом узле набором.

        Один запрос на весь экран: узлов больше двухсот, и запрос на узел
        означал бы двести с лишним походов в базу ради одной страницы.

        Товары считаются НЕ опубликованные, а все живые, в отличие от
        get_product_counts: спецификация описывает работу, а не витрину, и товар
        без характеристик часто именно поэтому и не опубликован.
        """
        query = """
            WITH RECURSIVE tree AS (
                SELECT id, name, parent_id, sort_order, 1 AS depth
                FROM mydb.categories
                WHERE parent_id IS NULL

                UNION ALL

                SELECT c.id, c.name, c.parent_id, c.sort_order, t.depth + 1
                FROM mydb.categories c
                JOIN tree t ON c.parent_id = t.id
            ),
            products_in_category AS (
                SELECT pg.category_id, p.id AS product_id
                FROM mydb.products p
                JOIN mydb.productgroup pg ON pg.id = p.group_id
                WHERE p.deleted_at IS NULL AND pg.deleted_at IS NULL
            ),
            product_counts AS (
                SELECT category_id, count(*)::int AS cnt
                FROM products_in_category
                GROUP BY category_id
            ),
            -- Экрану нужны только характеристики из наборов (у листа и
            -- унаследованные — тоже из наборов). По всем ~550 характеристикам
            -- поставщиков тот же подсчёт шёл в восемь раз дольше.
            important AS (
                SELECT DISTINCT attribute_id FROM mydb.category_attributes
            ),
            -- Связи товаров со значениями важных характеристик — один проход на
            -- два подсчёта ниже. MATERIALIZED явно: без него план посчитал бы
            -- соединение дважды.
            links AS MATERIALIZED (
                SELECT pic.category_id, pic.product_id,
                       av.attribute_id, av.id AS value_id, av.is_canonical
                FROM products_in_category pic
                JOIN mydb.product_attributes pa ON pa.product_id = pic.product_id
                JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
                JOIN important i ON i.attribute_id = av.attribute_id
            ),
            -- Сколько товаров узла имеют хоть одно значение — объектом на узел,
            -- по всем важным характеристикам, а не только по своему набору:
            -- строка, унаследованная от группы, должна показать товары листа.
            -- Долю считает экран: у категории без товаров она неизвестна, а не
            -- равна нулю.
            filled AS (
                SELECT category_id, jsonb_object_agg(attribute_id, cnt) AS filled
                FROM (
                    SELECT category_id, attribute_id, count(DISTINCT product_id)::int AS cnt
                    FROM links
                    GROUP BY category_id, attribute_id
                ) per_attribute
                GROUP BY category_id
            ),
            value_counts AS (
                SELECT attribute_id,
                       count(*)::int AS total,
                       count(*) FILTER (WHERE is_canonical)::int AS canonical
                FROM mydb.attribute_values
                GROUP BY attribute_id
            ),
            -- Сколько написаний ждут решения: не канон, и у живых товаров есть
            -- (то же, что очередь словаря).
            value_pending AS (
                SELECT attribute_id, count(DISTINCT value_id)::int AS cnt
                FROM links
                WHERE NOT is_canonical
                GROUP BY attribute_id
            )
            SELECT
                t.id, t.name, t.parent_id, t.depth,
                c.is_verified,
                NOT EXISTS (
                    SELECT 1 FROM mydb.categories ch
                    WHERE ch.parent_id = t.id
                ) AS is_leaf,
                COALESCE(pc.cnt, 0) AS product_count,
                COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'attribute_id',     a.id,
                            'name',             a.name,
                            'value_type',       a.value_type,
                            'unit',             a.unit,
                            'filter_type',      a.filter_type,
                            'is_required',      ca.is_required,
                            'sort_order',       ca.sort_order,
                            'values_total',     COALESCE(vc.total, 0),
                            'values_canonical', COALESCE(vc.canonical, 0),
                            'values_pending',   COALESCE(vp.cnt, 0),
                            'filled_count',     COALESCE((f.filled ->> a.id::text)::int, 0)
                        )
                        ORDER BY ca.sort_order, a.name
                    ) FILTER (WHERE a.id IS NOT NULL),
                    '[]'::jsonb
                ) AS attributes,
                COALESCE(f.filled, '{}'::jsonb) AS filled
            FROM tree t
            JOIN mydb.categories c ON c.id = t.id
            LEFT JOIN product_counts pc ON pc.category_id = t.id
            LEFT JOIN filled f ON f.category_id = t.id
            LEFT JOIN mydb.category_attributes ca ON ca.category_id = t.id
            LEFT JOIN mydb.attributes a ON a.id = ca.attribute_id
            LEFT JOIN value_counts vc ON vc.attribute_id = a.id
            LEFT JOIN value_pending vp ON vp.attribute_id = a.id
            GROUP BY t.id, t.name, t.parent_id, t.depth, t.sort_order,
                     c.is_verified, pc.cnt, f.filled
            ORDER BY t.depth, t.sort_order, t.name
        """
        rows = await self.pool.fetch(query)
        result = []
        for row in rows:
            item = dict(row)
            item["attributes"] = _decode_jsonb(item["attributes"])
            item["filled"] = _decode_jsonb(item["filled"], {})
            result.append(item)
        return result

    async def get_dictionary_usage(self) -> list[dict]:
        """Весь справочник характеристик с числом живых товаров у каждой.

        Считаются все живые товары, а не опубликованные, по той же причине, что
        и в get_spec_tree: экран описывает работу, а не витрину.
        """
        query = """
            WITH usage AS (
                SELECT av.attribute_id, count(DISTINCT p.id)::int AS cnt
                FROM mydb.attribute_values av
                JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
                JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
                JOIN mydb.productgroup pg ON pg.id = p.group_id AND pg.deleted_at IS NULL
                GROUP BY av.attribute_id
            )
            SELECT a.id, a.name, a.value_type, a.unit,
                   COALESCE(u.cnt, 0) AS product_count
            FROM mydb.attributes a
            LEFT JOIN usage u ON u.attribute_id = a.id
            ORDER BY product_count DESC, a.name
        """
        rows = await self.pool.fetch(query)
        return [dict(row) for row in rows]

    async def get_spec_for_leaves(self) -> list[dict]:
        """Спецификация листьев для нейронки: набор с учётом наследования.

        Объявленное на предке действует на всех потомков, поэтому набор листа
        собирается подъёмом по цепочке. Ближний предок побеждает дальнего:
        обязательность, проставленная у «Диванов», не отменяется тем, что у
        «Мебели» та же характеристика объявлена необязательной.
        """
        query = """
            WITH RECURSIVE tree AS (
                SELECT id, name, parent_id, 1 AS depth, ARRAY[name]::text[] AS path
                FROM mydb.categories
                WHERE parent_id IS NULL

                UNION ALL

                SELECT c.id, c.name, c.parent_id, t.depth + 1, t.path || c.name
                FROM mydb.categories c
                JOIN tree t ON c.parent_id = t.id
            ),
            leaves AS (
                SELECT t.* FROM tree t
                WHERE NOT EXISTS (
                    SELECT 1 FROM mydb.categories ch
                    WHERE ch.parent_id = t.id
                )
            ),
            -- Цепочка предков листа вместе с ним самим; distance = 0 у самого листа.
            chain AS (
                SELECT l.id AS leaf_id, l.id AS node_id, 0 AS distance
                FROM leaves l

                UNION ALL

                SELECT ch.leaf_id, c.parent_id, ch.distance + 1
                FROM chain ch
                JOIN mydb.categories c ON c.id = ch.node_id
                WHERE c.parent_id IS NOT NULL
            ),
            declared AS (
                SELECT DISTINCT ON (ch.leaf_id, ca.attribute_id)
                       ch.leaf_id, ca.attribute_id, ca.is_required, ca.sort_order
                FROM chain ch
                JOIN mydb.category_attributes ca ON ca.category_id = ch.node_id
                ORDER BY ch.leaf_id, ca.attribute_id, ch.distance
            )
            SELECT
                l.id, l.name, l.path,
                COALESCE(
                    jsonb_agg(
                        jsonb_build_object(
                            'name',       a.name,
                            'value_type', a.value_type,
                            'unit',       a.unit,
                            'required',   d.is_required,
                            'values',     COALESCE(cv.values, '[]'::jsonb)
                        )
                        ORDER BY d.sort_order, a.name
                    ) FILTER (WHERE a.id IS NOT NULL),
                    '[]'::jsonb
                ) AS attributes
            FROM leaves l
            LEFT JOIN declared d ON d.leaf_id = l.id
            LEFT JOIN mydb.attributes a ON a.id = d.attribute_id
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(av.display_value ORDER BY av.sort_order, av.display_value) AS values
                FROM mydb.attribute_values av
                WHERE av.attribute_id = a.id AND av.is_canonical
            ) cv ON true
            GROUP BY l.id, l.name, l.path
            HAVING COUNT(a.id) > 0
            ORDER BY l.name
        """
        rows = await self.pool.fetch(query)
        result = []
        for row in rows:
            item = dict(row)
            item["attributes"] = _decode_jsonb(item["attributes"])
            result.append(item)
        return result

    # --- Category Suggestions ---

    async def suggest_categories(self, items: list[dict], company_id: int) -> list[dict]:
        """Создать одну или несколько предложенных категорий атомарно.

        items — список dict с ключами: name, parent_id (int | None), parent_index (int | None).
        parent_index ссылается на индекс в этом же списке (для пакетного создания родитель+потомок).
        Возвращает список созданных категорий.
        """
        created = []
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for i, item in enumerate(items):
                    parent_id = item.get("parent_id")
                    parent_index = item.get("parent_index")

                    if parent_index is not None:
                        if parent_index < 0 or parent_index >= len(created):
                            raise CategoryCyclicReference(
                                f"parent_index={parent_index} ссылается на ещё не созданную категорию"
                            )
                        parent_id = created[parent_index]["id"]

                    if parent_id is not None:
                        parent_exists = await conn.fetchval(
                            "SELECT id FROM mydb.categories WHERE id = $1", parent_id
                        )
                        if not parent_exists:
                            raise CategoryCyclicReference(
                                f"Родительская категория с id={parent_id} не существует"
                            )

                    holder = await self._find_name_holder(conn, item["name"])
                    if holder:
                        raise CategoryExists(_name_taken_message(item["name"], holder))

                    slug = await generate_unique_slug(conn, "categories", item["name"])

                    query = """
                        INSERT INTO mydb.categories
                            (name, slug, parent_id, sort_order, image_url,
                             is_verified, suggested_by_company_id)
                        VALUES ($1, $2, $3, 0, '', FALSE, $4)
                        RETURNING *
                    """
                    try:
                        row = await conn.fetchrow(query, item["name"], slug, parent_id, company_id)
                    except asyncpg.UniqueViolationError as e:
                        if 'name' in str(e):
                            raise CategoryExists(f"Категория '{item['name']}' уже существует")
                        raise CategoryExists("Категория с такими параметрами уже существует")

                    created.append(dict(row))

        return created

    async def get_unverified(self) -> list[dict]:
        """Получить все неверифицированные категории с названием компании."""
        query = """
            SELECT c.*, comp.name AS company_name
            FROM mydb.categories c
            LEFT JOIN mydb.companies comp ON c.suggested_by_company_id = comp.id
            WHERE c.is_verified = FALSE
            ORDER BY c.id
        """
        rows = await self.pool.fetch(query)
        return [dict(r) for r in rows]

    async def get_unverified_by_company(self, company_id: int) -> list[asyncpg.Record]:
        """Получить неверифицированные категории конкретной компании."""
        query = """
            SELECT * FROM mydb.categories
            WHERE is_verified = FALSE AND suggested_by_company_id = $1
            ORDER BY sort_order, id
        """
        return await self.pool.fetch(query, company_id)

    async def delete_suggestion(self, category_id: int, company_id: int) -> bool:
        """Удалить предложенную (неверифицированную) категорию компании.

        Возвращает True если удалена, False если не найдена.
        Бросает исключение если есть привязанные товары или дочерние категории.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    """SELECT id FROM mydb.categories
                       WHERE id = $1 AND is_verified = FALSE
                             AND suggested_by_company_id = $2""",
                    category_id, company_id,
                )
                if not row:
                    return False

                has_children = await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM mydb.categories WHERE parent_id = $1)",
                    category_id,
                )
                if has_children:
                    raise CategoryCyclicReference(
                        "Невозможно удалить категорию: есть дочерние категории"
                    )

                # Мягко удалённые считаются тоже: их строка держит группу, и триггеры
                # prevent_hard_delete_productgroup/_category ответили бы RaiseError, то есть 500.
                has_products = await conn.fetchval(
                    """SELECT EXISTS(
                        SELECT 1 FROM mydb.products p
                        JOIN mydb.productgroup pg ON p.group_id = pg.id
                        WHERE pg.category_id = $1
                    )""",
                    category_id,
                )
                if has_products:
                    raise CategoryExists(
                        "Невозможно удалить категорию: есть привязанные товары"
                    )

                # Чистим пустые productgroup (и их вариационные атрибуты) перед удалением категории
                await conn.execute(
                    """DELETE FROM mydb.productgroup_variation_attributes
                       WHERE productgroup_id IN (
                           SELECT id FROM mydb.productgroup WHERE category_id = $1
                       )""",
                    category_id,
                )
                await conn.execute(
                    "DELETE FROM mydb.productgroup WHERE category_id = $1",
                    category_id,
                )

                await conn.execute(
                    "DELETE FROM mydb.categories WHERE id = $1", category_id
                )
                return True

    async def approve(
        self, category_id: int, admin_user_id: int | None, *, parent_id: int | None = None,
        actor: str | None = None,
    ) -> dict | None:
        """Одобрить категорию: is_verified=true, записать кто и когда.

        Если передан parent_id — также переносит категорию в новое место каталога.
        Перед этим проверяет, что новый родитель существует, верифицирован и не создаёт цикл.
        """
        # _check_cyclic_reference только читает — выполняем до открытия транзакции (меньший диф).
        if parent_id is not None:
            await self._check_cyclic_reference(category_id, parent_id)

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if parent_id is not None:
                    # Проверяем что новый родитель существует и верифицирован
                    parent_exists = await conn.fetchval(
                        "SELECT id FROM mydb.categories WHERE id = $1 AND is_verified = TRUE",
                        parent_id,
                    )
                    if not parent_exists:
                        raise CategoryCyclicReference(
                            f"Родительская категория id={parent_id} не существует или не верифицирована"
                        )

                    query = """
                        UPDATE mydb.categories
                        SET is_verified = TRUE,
                            verified_by_user_id = $2,
                            verified_at = NOW(),
                            parent_id = $3
                        WHERE id = $1 AND is_verified = FALSE
                        RETURNING *
                    """
                    row = await conn.fetchrow(query, category_id, admin_user_id, parent_id)
                else:
                    query = """
                        UPDATE mydb.categories
                        SET is_verified = TRUE,
                            verified_by_user_id = $2,
                            verified_at = NOW()
                        WHERE id = $1 AND is_verified = FALSE
                        RETURNING *
                    """
                    row = await conn.fetchrow(query, category_id, admin_user_id)

                if row is not None:
                    effective_actor = actor if actor is not None else f"admin:{admin_user_id}"
                    await self._log_audit(
                        conn, action="approve", category_id=category_id,
                        category_name=row["name"], actor=effective_actor,
                        details={"parent_id": parent_id},
                    )
                return dict(row) if row else None

    # --- Audit log ---

    async def _log_audit(
        self, conn: asyncpg.Connection, *, action: str, category_id: int | None,
        category_name: str | None, actor: str, details: dict | None = None,
    ) -> None:
        """Записать строку аудита в той же транзакции, что и операция."""
        await conn.execute(
            """
            INSERT INTO mydb.category_audit_log
                (action, category_id, category_name, actor, details)
            VALUES ($1, $2, $3, $4, $5::jsonb)
            """,
            action, category_id, category_name, actor,
            # Голый dict: кодек jsonb пула (database.py) сам делает json.dumps.
            # Свой dumps поверх — двойное кодирование, details осядет строкой.
            details,
        )

    async def list_audit(
        self, *, actor: str | None = None, category_id: int | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """Лента аудита каталога (новые сверху) с опциональными фильтрами."""
        conditions = []
        params: list = []
        if actor is not None:
            params.append(actor)
            conditions.append(f"actor = ${len(params)}")
        if category_id is not None:
            params.append(category_id)
            conditions.append(f"category_id = ${len(params)}")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)
        query = f"""
            SELECT id, action, category_id, category_name, actor, details, created_at
            FROM mydb.category_audit_log
            {where}
            ORDER BY created_at DESC, id DESC
            LIMIT ${len(params)}
        """
        rows = await self.pool.fetch(query, *params)
        result = []
        for r in rows:
            d = dict(r)
            if isinstance(d.get("details"), str):
                d["details"] = json.loads(d["details"])
            result.append(d)
        return result

    # Колонки поимённо, а не `m.*`: снимки (`source_snapshot`, `source_rooms`,
    # `source_attributes`) — это строка категории целиком на каждый элемент
    # списка, а экрану они не нужны вовсе. Заодно уходит пара одноимённых
    # колонок в одном ответе: `m.*` привозил свои `source_name`/`target_name`
    # рядом с вычисленными, и какая доедет, решал порядок в `dict(record)`.
    # Что считать незакрытым: откат применён, а папки импортёра остались на цели.
    # Два исхода, одно следствие — импортёр не ответил (`failed`) либо списка
    # папок нет и возвращать нечем (`unknown`). Строка тут единственный
    # оставшийся след: тост человек закроет, а товары этих папок уведёт в цель
    # ближайший импорт. Условие по записанному исходу, а не по самим папкам: у
    # откатов старше миграции 177 список пуст ровно так же, как у сегодняшней
    # неудачи, и экран показал бы всю прошлую историю.
    _PENDING_IMPORT_MAPPINGS_SQL = """
        m.status = 'reverted'
        AND m.import_mappings_status IN ('failed', 'unknown')
    """

    # Колонки поимённо, а не `m.*`: снимки (`source_snapshot`, `source_rooms`,
    # `source_attributes`) — это строка категории целиком на каждый элемент
    # списка, а экрану они не нужны вовсе. Заодно уходит пара одноимённых
    # колонок в одном ответе: `m.*` привозил свои `source_name`/`target_name`
    # рядом с вычисленными, и какая доедет, решал порядок в `dict(record)`.
    _MERGE_LIST_SQL = """
        SELECT m.id, m.source_id, m.target_id, m.performed_by, m.performed_at,
               m.status, m.reverted_at, m.reverted_by,
               COALESCE(s.name, m.source_name) AS source_name,
               COALESCE(t.name, m.target_name) AS target_name,
               m.import_mapping_ids IS NOT NULL AS import_mappings_known,
               m.import_mappings_status,
               ({pending}) AS import_mappings_pending,
               -- Повторится ли вызов на самом деле. Экран подписывает кнопку
               -- этим, а не статусом: у строки `failed` цель могла с тех пор
               -- исчезнуть, и `retry_import_mappings` уйдёт в ветку «двигать
               -- нечем». Условие повторяет ту же развилку — иначе кнопка
               -- обещает возврат, а сервер молча отмечает разбор. `unknown`
               -- тоже: откат, пришедший, пока объединение ещё ждало импортёра,
               -- записал `unknown`, а ids легли в строку уже после него — и
               -- сервис такую строку вернёт, а не отметит.
               (m.status = 'reverted'
                AND m.import_mappings_status IN ('failed', 'unknown')
                AND m.import_mapping_ids IS NOT NULL
                AND cardinality(m.import_mapping_ids) > 0
                AND m.import_mappings_target_id IS NOT NULL
                AND mydb.live_category_id(m.target_id) IS NOT NULL) AS import_mappings_can_retry,
               (SELECT COUNT(*) FROM mydb.category_merge_items i WHERE i.merge_id = m.id) AS products_moved
        FROM mydb.category_merges m
        LEFT JOIN mydb.categories s ON s.id = m.source_id
        LEFT JOIN mydb.categories t ON t.id = m.target_id
        {where}
        ORDER BY m.performed_at DESC
    """

    async def list_merges(
        self, status: str | None = "active", *, pending_import_mappings: bool = False,
    ) -> list[dict]:
        """Список операций объединения (для админ-ленты).

        `pending_import_mappings` — отдельный срез: откаченные объединения, чьи
        папки импортёра не вернулись. Отдельный, потому что экран показывает
        активные объединения (`status=active`), а эти по определению
        откаченные, и внутри активного списка их было бы не видно.
        """
        sql = self._MERGE_LIST_SQL.replace(
            "{pending}", self._PENDING_IMPORT_MAPPINGS_SQL.strip()
        )
        if pending_import_mappings:
            rows = await self.pool.fetch(
                sql.format(where=f"WHERE {self._PENDING_IMPORT_MAPPINGS_SQL}")
            )
        elif status is not None:
            rows = await self.pool.fetch(sql.format(where="WHERE m.status = $1"), status)
        else:
            rows = await self.pool.fetch(sql.format(where=""))
        return [dict(r) for r in rows]

    # --- Bulk import helpers ---

    async def find_by_names_ci(
        self, conn: asyncpg.Connection, names: list[str]
    ) -> list[asyncpg.Record]:
        """Bulk lookup categories by case-insensitive name."""
        query = """
            SELECT id, name
            FROM mydb.categories
            WHERE lower(name) = ANY($1::text[])
        """
        return await conn.fetch(query, [n.lower() for n in names])

    async def find_or_create_suggested_bulk(
        self, conn: asyncpg.Connection, names: list[str], company_id: int
    ) -> list[asyncpg.Record]:
        """
        For each name: return existing unverified category with that name (CI),
        or create a new suggested category. Returns one record per name.
        """
        results = []
        for name in names:
            existing = await conn.fetchrow(
                "SELECT id, name FROM mydb.categories WHERE lower(name) = lower($1) AND is_verified = FALSE",
                name,
            )
            if existing:
                results.append(existing)
            else:
                slug = await generate_unique_slug(conn, "categories", name)
                row = await conn.fetchrow(
                    """
                    INSERT INTO mydb.categories
                        (name, slug, parent_id, sort_order, image_url, is_verified, suggested_by_company_id)
                    VALUES ($1, $2, NULL, 0, '', FALSE, $3)
                    RETURNING id, name
                    """,
                    name, slug, company_id,
                )
                results.append(row)
        return results

    async def merge_category(
        self, source_id: int, target_id: int, actor: str, *, require_unverified_source: bool = False,
    ) -> dict:
        """Объединить категорию source в target: товары переезжают, source удаляется.

        Строк-надгробий в дереве больше нет (миграция 168). Для отката запись
        объединения хранит снимок источника — строку категории, привязки комнат и
        характеристик, — а category_merge_items помнит, откуда пришла каждая группа.
        Удалённый id остаётся разрешимым: mydb.live_category_id ведёт его по
        активным объединениям к живой цели (подсказка «объединена с …», импорт по
        папке, которую ещё не перенацелили).

        Источник с подкатегориями не объединяется: parent_id стоит с ON DELETE
        CASCADE, и удаление снесло бы потомков вместе с ним.

        `require_unverified_source` — для отклонения предложения: та ручка
        обязана отказать по живой категории каталога, иначе «отклонить
        предложение» стало бы способом снести проверенный раздел.

        Возвращает {"merge_id", "product_group_ids", "room_ids", "copied_room_ids"}.
        `room_ids` — комнаты источника (их состав изменился), `copied_room_ids` —
        те из них, куда привязка правда переехала на цель: только их поддерево
        нуждается в ресинке room_ids.
        """
        if source_id == target_id:
            raise CategoryCyclicReference("Нельзя объединить категорию саму с собой")

        try:
            return await self._merge_category_tx(
                source_id, target_id, actor, require_unverified_source=require_unverified_source
            )
        except (asyncpg.DeadlockDetectedError, asyncpg.ForeignKeyViolationError) as exc:
            # Два админа объединяют A→B и B→A одновременно: каждая транзакция
            # держит FOR UPDATE на своём источнике, а перенос групп просит
            # FOR KEY SHARE на чужом. Postgres снимает одну — наружу это должно
            # уйти понятным 409, а не пятисоткой.
            #
            # Нарушение внешнего ключа значит то же самое — строка, на которую
            # мы только что сослались, исчезла, — и тоже лечится повтором.
            # Цель после замка выше из-под нас уже не уходит: DELETE берёт
            # замок строки, конфликтующий с KEY SHARE. Остаются ключи, которых
            # замок не касается: комната у `room_categories.room_id` и группа у
            # `category_merge_items.productgroup_id` могут быть удалены
            # параллельно.
            logger.warning(
                "Объединение %s→%s не прошло из-за встречной операции: %s",
                source_id, target_id, type(exc).__name__,
            )
            raise CategoryMergeConflict(_MERGE_DEADLOCK_MESSAGE) from None

    async def _merge_category_tx(
        self, source_id: int, target_id: int, actor: str, *, require_unverified_source: bool,
    ) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # FOR KEY SHARE, а не голый SELECT: ровно этот замок берёт
                # проверка внешнего ключа, когда ниже группы переезжают на цель.
                # Без него соседнее объединение (B→C) успевало удалить цель между
                # проверкой и переносом, и наружу уходила ForeignKeyViolationError
                # пятисоткой. FOR UPDATE здесь не нужен: цель мы не меняем, а он
                # блокировал бы её чтение соседями.
                target = await conn.fetchrow(
                    "SELECT id, name FROM mydb.categories "
                    "WHERE id = $1 AND is_verified = TRUE FOR KEY SHARE",
                    target_id,
                )
                if not target:
                    raise CategoryCyclicReference(
                        f"Целевая категория id={target_id} не существует или не верифицирована"
                    )

                source = await conn.fetchrow(
                    "SELECT id, name, is_verified FROM mydb.categories WHERE id = $1 FOR UPDATE",
                    source_id,
                )
                if not source:
                    raise CategoryCyclicReference(f"Категория id={source_id} не найдена")

                if require_unverified_source and source["is_verified"]:
                    raise CategoryCyclicReference(
                        f"«{source['name']}» (id={source_id}) — проверенная категория каталога, "
                        "а не предложение. Отклонять можно только предложения; "
                        "живую категорию объединяют через /categories/{id}/merge."
                    )

                children = await conn.fetch(
                    "SELECT id FROM mydb.categories WHERE parent_id = $1 ORDER BY id",
                    source_id,
                )
                if children:
                    raise CategoryCyclicReference(
                        f"У «{source['name']}» есть подкатегории "
                        f"({', '.join(str(c['id']) for c in children)}) — "
                        "сначала перенесите или объедините их"
                    )

                groups = await conn.fetch(
                    "SELECT id FROM mydb.productgroup WHERE category_id = $1",
                    source_id,
                )
                group_ids = [g["id"] for g in groups]

                # Снимок собирается в той же вставке, из самой строки: без
                # круга через Python и кодек jsonb.
                merge_id = await conn.fetchval(
                    """
                    INSERT INTO mydb.category_merges
                        (source_id, target_id, performed_by, source_name, target_name,
                         source_snapshot, source_rooms, source_attributes)
                    SELECT c.id, $2, $3, c.name, $4,
                           to_jsonb(c),
                           COALESCE((SELECT jsonb_agg(to_jsonb(rc) ORDER BY rc.room_id)
                                     FROM mydb.room_categories rc
                                     WHERE rc.category_id = c.id), '[]'::jsonb),
                           COALESCE((SELECT jsonb_agg(to_jsonb(ca) ORDER BY ca.attribute_id)
                                     FROM mydb.category_attributes ca
                                     WHERE ca.category_id = c.id), '[]'::jsonb)
                    FROM mydb.categories c
                    WHERE c.id = $1
                    RETURNING id
                    """,
                    source_id, target_id, actor, target["name"],
                )

                # Одним оператором, а не строкой на группу: в папке поставщика
                # бывают тысячи карточек, и тысяча круговых запросов идёт внутри
                # транзакции, которая держит FOR UPDATE на категории. Проходка
                # «Освещения» из 27 объединений подряд в это уже упиралась.
                if group_ids:
                    await conn.execute(
                        """
                        INSERT INTO mydb.category_merge_items (merge_id, productgroup_id, from_category_id)
                        SELECT $1, gid, $3 FROM unnest($2::int[]) AS gid
                        """,
                        merge_id, group_ids, source_id,
                    )

                await conn.execute(
                    "UPDATE mydb.productgroup SET category_id = $1 WHERE category_id = $2",
                    target_id, source_id,
                )

                # Комнаты держат категорию по id. Товары переехали в target, а
                # привязка источника исчезнет вместе с ним — и комната потеряла бы
                # их и в фиде, и в room_ids Typesense. Копируем привязку на target,
                # кроме комнат, где target или его предок уже есть (там товары и
                # так в комнате, а потомок при привязанном предке — запрещённое
                # состояние). Откат вернёт привязки источника из снимка; привязка
                # target после отката остаётся — шире, но без потерь.
                room_rows = await conn.fetch(
                    "SELECT room_id FROM mydb.room_categories WHERE category_id = $1",
                    source_id,
                )
                room_ids = [r["room_id"] for r in room_rows]
                copied_room_ids: list[int] = []
                if room_ids:
                    copied = await conn.fetch(
                        """
                        INSERT INTO mydb.room_categories (room_id, category_id, sort_order)
                        SELECT rc.room_id, $2, rc.sort_order
                        FROM mydb.room_categories rc
                        WHERE rc.category_id = $1
                          AND NOT EXISTS (
                              WITH RECURSIVE up AS (
                                  SELECT id, parent_id FROM mydb.categories WHERE id = $2
                                  UNION ALL
                                  SELECT c.id, c.parent_id
                                  FROM mydb.categories c JOIN up ON c.id = up.parent_id
                              )
                              SELECT 1 FROM mydb.room_categories bound
                              JOIN up ON up.id = bound.category_id
                              WHERE bound.room_id = rc.room_id
                          )
                        ON CONFLICT DO NOTHING
                        RETURNING room_id
                        """,
                        source_id, target_id,
                    )
                    copied_room_ids = [r["room_id"] for r in copied]

                # Привязки комнат и характеристики источника уходят каскадом —
                # они уже в снимке. Живых товаров в источнике нет: их перенесли
                # выше, так что триггер prevent_hard_delete_category не сработает.
                await conn.execute("DELETE FROM mydb.categories WHERE id = $1", source_id)

                await self._log_audit(
                    conn, action="merge", category_id=source_id,
                    category_name=source["name"], actor=actor,
                    details={"target_id": target_id, "merge_id": merge_id,
                             "products_moved": len(group_ids), "room_ids": room_ids,
                             "copied_room_ids": copied_room_ids},
                )

                return {
                    "merge_id": merge_id,
                    "product_group_ids": group_ids,
                    "room_ids": room_ids,
                    "copied_room_ids": copied_room_ids,
                }

    async def _assert_snapshot_fits(self, conn: asyncpg.Connection, merge_id: int) -> None:
        """Отказать словами, если снимок не покрывает NOT NULL-колонки таблиц.

        Откат воссоздаёт строки через `jsonb_populate_record` от NULL-записи:
        ключа нет — колонка NULL, умолчание не применяется. Миграции
        forward-only, а откат обещан бессрочный, поэтому первая же новая
        NOT NULL-колонка в `categories` роняла бы откат всех старых
        объединений нарушением ограничения из глубины asyncpg. Здесь это
        превращается в понятный отказ с именами колонок: починка — доложить
        значения в снимки миграцией, а не гадать по трейсу.

        Пустые списки привязок и характеристик пропускаются: восстанавливать
        нечего, и требовать от них колонок не с чего.
        """
        problems = await conn.fetchval(_SNAPSHOT_FIT_SQL, merge_id)
        if problems:
            raise CategoryCyclicReference(
                f"Снимок объединения id={merge_id} снят до появления обязательных колонок "
                f"({problems}) — откатить его нельзя, снимок нужно дополнить миграцией"
            )

    async def set_import_mappings_status(self, merge_id: int, status: str) -> None:
        """Записать, чем кончился возврат папок импортёра при откате.

        Пишется после HTTP-вызова, отдельно от транзакции отката: держать ради
        соседнего сервиса открытую транзакцию с FOR UPDATE на категории нельзя.
        Слово, а не вывод по косвенным признакам: у объединения, откаченного до
        миграции 177, список папок пуст ровно так же, как у сегодняшнего
        отката, которому импортёр не ответил.

        Пессимистичный исход и цель возврата ставит сама транзакция отката,
        здесь его только уточняют: успех после удачного вызова, `resolved`
        после того, как человек разобрался.
        """
        await self.pool.execute(
            "UPDATE mydb.category_merges SET import_mappings_status = $2 WHERE id = $1",
            merge_id, status,
        )

    async def get_import_mappings_state(self, merge_id: int) -> dict | None:
        """Всё, что нужно для повтора неудавшегося возврата папок.

        `moved_from` считается заново: папки стоят там, куда их увело
        объединение, а цель с тех пор могла объединиться дальше.
        """
        row = await self.pool.fetchrow(
            """
            SELECT id, status, import_mappings_status, import_mappings_target_id,
                   import_mapping_ids,
                   mydb.live_category_id(target_id) AS moved_from
            FROM mydb.category_merges
            WHERE id = $1
            """,
            merge_id,
        )
        return dict(row) if row else None

    async def save_import_mapping_ids(self, merge_id: int, mapping_ids: list[int]) -> None:
        """Запомнить, какие папки импортёра перенацелило объединение.

        Пишется вне транзакции объединения: ретаргет — HTTP-вызов в соседний
        сервис, и держать ради него открытую транзакцию с FOR UPDATE на
        категории нельзя. Провал самой записи мерж тоже не роняет — колонка
        останется NULL, а это ровно то, что читает откат как «вернуть папки
        нечем».
        """
        await self.pool.execute(
            "UPDATE mydb.category_merges SET import_mapping_ids = $2::bigint[] WHERE id = $1",
            merge_id, mapping_ids,
        )

    async def revert_merge(
        self, merge_id: int, actor: str, retarget_id: int | None = None,
    ) -> dict:
        """Откатить объединение: воссоздать источник из снимка и вернуть ему группы.

        Источник встаёт с прежним id (последовательность id не переиспользует,
        так что он свободен), именем, slug, местом в дереве, привязками комнат и
        характеристиками. Группы берутся из той категории, где они сейчас: если
        цель с тех пор сама объединилась дальше, mydb.live_category_id ведёт по
        цепочке. С retarget_id группы уходят в третью категорию, а источник всё
        равно воссоздаётся — пустым.

        Отказ, пока имя источника занято или его родителя больше нет (сначала
        откатите объединение родителя). Привязки к удалённым комнатам и
        характеристикам пропускаются молча: восстанавливать их не к чему.

        Возвращает {"restored_to", "source_id", "product_group_ids", "room_ids",
        "moved_from", "import_mapping_ids"}. Последние два нужны сервису, чтобы
        вернуть папки импортёра туда же, куда уехали группы.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                merge = await conn.fetchrow(
                    """
                    SELECT id, source_id, target_id, status, import_mapping_ids,
                           source_snapshot IS NOT NULL AS has_snapshot,
                           source_snapshot->>'name' AS source_name,
                           source_snapshot->>'slug' AS source_slug,
                           (source_snapshot->>'parent_id')::int AS source_parent_id
                    FROM mydb.category_merges
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    merge_id,
                )
                if not merge:
                    raise CategoryCyclicReference(f"Объединение id={merge_id} не найдено")
                if merge["status"] != "active":
                    raise CategoryCyclicReference(_merge_not_active_message(merge_id, merge["status"]))
                if not merge["has_snapshot"]:
                    raise CategoryCyclicReference(
                        f"У объединения id={merge_id} нет снимка источника — откатить его нельзя"
                    )

                source_id = merge["source_id"]
                source_name = merge["source_name"]
                if await conn.fetchval("SELECT 1 FROM mydb.categories WHERE id = $1", source_id):
                    raise CategoryCyclicReference(
                        f"Категория id={source_id} уже существует — объединение id={merge_id} "
                        "расходится с деревом, откатывать нечего"
                    )

                destination = retarget_id if retarget_id is not None else source_id
                if retarget_id is not None:
                    # Та же проверка, что у цели объединения: непроверенная
                    # категория не входит в is_public товара, и перенос увёл бы
                    # их с витрины молча.
                    dest = await conn.fetchrow(
                        "SELECT id, is_verified FROM mydb.categories WHERE id = $1 FOR KEY SHARE",
                        retarget_id,
                    )
                    if not dest:
                        raise CategoryCyclicReference(
                            f"Категория назначения id={retarget_id} не найдена"
                        )
                    if not dest["is_verified"]:
                        raise CategoryCyclicReference(
                            f"Категория назначения id={retarget_id} не верифицирована — "
                            "товары ушли бы с витрины. Выберите проверенную категорию."
                        )

                parent_id = merge["source_parent_id"]
                if parent_id is not None and not await conn.fetchval(
                    "SELECT 1 FROM mydb.categories WHERE id = $1", parent_id
                ):
                    raise CategoryCyclicReference(
                        f"Родителя «{source_name}» (id={parent_id}) больше нет — "
                        "сначала откатите объединение, которое его удалило"
                    )

                # Имя за время жизни объединения мог занять кто угодно: проверяем
                # до вставки, иначе уникальный индекс сорвал бы транзакцию
                # пятисоткой из глубины asyncpg вместо понятного отказа.
                holder = await self._find_name_holder(conn, source_name, source_id)
                if holder:
                    raise CategoryExists(
                        f"{_name_taken_message(source_name, holder)} "
                        "Пока имя занято, объединение откатить нельзя."
                    )

                await self._assert_snapshot_fits(conn, merge_id)

                # Slug уникален глобально; занят — выдаём новый, адрес категории
                # при этом меняется.
                slug = merge["source_slug"]
                if await conn.fetchval("SELECT 1 FROM mydb.categories WHERE slug = $1", slug):
                    slug = await generate_unique_slug(conn, "categories", source_name)

                await conn.execute(
                    """
                    INSERT INTO mydb.categories
                    SELECT * FROM jsonb_populate_record(
                        NULL::mydb.categories,
                        (SELECT source_snapshot || jsonb_build_object('slug', $2::text)
                         FROM mydb.category_merges WHERE id = $1)
                    )
                    """,
                    merge_id, slug,
                )

                restored_rooms = await conn.fetch(
                    """
                    INSERT INTO mydb.room_categories
                    SELECT r.*
                    FROM mydb.category_merges m,
                         jsonb_populate_recordset(NULL::mydb.room_categories, m.source_rooms) r
                    WHERE m.id = $1
                      AND EXISTS (SELECT 1 FROM mydb.rooms x WHERE x.id = r.room_id)
                    ON CONFLICT DO NOTHING
                    RETURNING room_id
                    """,
                    merge_id,
                )
                room_ids = [r["room_id"] for r in restored_rooms]

                await conn.execute(
                    """
                    INSERT INTO mydb.category_attributes
                    SELECT a.*
                    FROM mydb.category_merges m,
                         jsonb_populate_recordset(NULL::mydb.category_attributes, m.source_attributes) a
                    WHERE m.id = $1
                      AND EXISTS (SELECT 1 FROM mydb.attributes x WHERE x.id = a.attribute_id)
                    ON CONFLICT DO NOTHING
                    """,
                    merge_id,
                )

                # То же значение, что стоит в UPDATE ниже: функция STABLE, в одной
                # транзакции ответ не меняется. Отдельно — чтобы сервис знал,
                # откуда возвращать папки импортёра.
                moved_from = await conn.fetchval(
                    "SELECT mydb.live_category_id($1)", merge["target_id"]
                )

                moved = await conn.fetch(
                    """
                    UPDATE mydb.productgroup pg
                    SET category_id = $2
                    FROM mydb.category_merge_items i
                    WHERE i.merge_id = $1
                      AND pg.id = i.productgroup_id
                      AND pg.category_id = mydb.live_category_id($3)
                    RETURNING pg.id
                    """,
                    merge_id, destination, merge["target_id"],
                )
                moved_ids = [r["id"] for r in moved]

                # Исход по папкам импортёра ставится пессимистично и в этой же
                # транзакции: сам вызов уйдёт по HTTP после коммита и умеет не
                # дойти вместе с записью своего результата. Тогда строка
                # остаётся `failed` — видимой и чинимой с экрана. Наоборот
                # (писать только по факту) отказ прятал бы застрявшие папки
                # совсем, а это ровно то, ради чего всё делалось. Успех снимает
                # тревогу отдельной записью.
                await conn.execute(
                    """
                    UPDATE mydb.category_merges
                    SET status = 'reverted', reverted_at = NOW(), reverted_by = $2,
                        import_mappings_target_id = $3,
                        import_mappings_status = CASE
                            WHEN import_mapping_ids IS NULL THEN 'unknown'
                            WHEN cardinality(import_mapping_ids) = 0 THEN 'none'
                            -- Живой цели нет: папки стоят там, откуда их некому
                            -- забрать, и вызова не будет вовсе. Ветка обязана
                            -- совпадать с `_restore_import_mappings`, иначе
                            -- строка обещает повтор, которого не случится.
                            WHEN mydb.live_category_id(target_id) IS NULL THEN 'unknown'
                            ELSE 'failed'
                        END
                    WHERE id = $1
                    """,
                    merge_id, actor, destination,
                )

                await self._log_audit(
                    conn, action="revert_merge", category_id=source_id,
                    category_name=source_name, actor=actor,
                    details={"merge_id": merge_id, "restored_to": destination,
                             "products_moved": len(moved_ids), "room_ids": room_ids,
                             "retargeted": retarget_id is not None},
                )

                return {
                    "restored_to": destination,
                    "source_id": source_id,
                    "product_group_ids": moved_ids,
                    "room_ids": room_ids,
                    "moved_from": moved_from,
                    "import_mapping_ids": list(merge["import_mapping_ids"] or []),
                    "has_import_mapping_ids": merge["import_mapping_ids"] is not None,
                }

    async def reject_and_create(
        self,
        *,
        rejected_id: int,
        name: str,
        parent_id: int | None,
        sort_order: int,
        admin_user_id: int,
        actor: str,
    ) -> dict:
        """Отклонить предложение и создать на его месте новую категорию.

        Порядок внутри транзакции обязателен, и держится он на уникальности
        имени: отклонённое предложение обязано исчезнуть ДО вставки новой
        категории. Пока вставка шла первой, назвать новую категорию именем
        предложения было нельзя вовсе, хотя ради этого ручку обычно и зовут:
        меняют место в дереве, а не название. Обходились строчной буквой, и в
        каталоге оседали «клей» и «лепной декор». После миграции 167 строчная
        буква тоже не спасает, потому что регистр больше не различается.

        Проверка занятости идёт после удаления по той же причине: до него имя
        держит сама отклоняемая строка.

        Товары отвязываются до удаления: без отвязки их утащил бы FK
        `productgroup.category_id` со своим ON DELETE SET NULL, а живые товары
        вдобавок отбил бы триггер `prevent_hard_delete_category`. Колонка
        nullable, поэтому отвязка допустима.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                rejected = await conn.fetchrow(
                    "SELECT id, name FROM mydb.categories WHERE id = $1 AND is_verified = FALSE",
                    rejected_id,
                )
                if not rejected:
                    raise CategoryCyclicReference(
                        f"Категория id={rejected_id} не найдена или уже верифицирована"
                    )

                if parent_id is not None:
                    parent_exists = await conn.fetchval(
                        "SELECT id FROM mydb.categories WHERE id = $1", parent_id
                    )
                    if not parent_exists:
                        raise CategoryCyclicReference(
                            f"Родительская категория с id={parent_id} не существует"
                        )

                group_rows = await conn.fetch(
                    "SELECT id FROM mydb.productgroup WHERE category_id = $1", rejected_id
                )
                group_ids = [r["id"] for r in group_rows]

                # Товары считаются отдельно от карточек: это число уезжает
                # человеку словами «перенесли N товаров».
                product_rows = await conn.fetch(
                    """
                    SELECT p.id FROM mydb.products p
                    JOIN mydb.productgroup pg ON p.group_id = pg.id
                    WHERE pg.category_id = $1
                      AND p.deleted_at IS NULL
                    """,
                    rejected_id,
                )
                product_ids = [r["id"] for r in product_rows]

                if group_ids:
                    await conn.execute(
                        "UPDATE mydb.productgroup SET category_id = NULL WHERE category_id = $1",
                        rejected_id,
                    )

                await conn.execute(
                    "DELETE FROM mydb.categories WHERE id = $1", rejected_id
                )
                await self._log_audit(
                    conn, action="delete", category_id=rejected_id,
                    category_name=rejected["name"], actor=actor,
                    details={"reason": "reject_and_create"},
                )

                holder = await self._find_name_holder(conn, name)
                if holder:
                    raise CategoryExists(_name_taken_message(name, holder))

                slug = await generate_unique_slug(conn, "categories", name)
                query = """
                    INSERT INTO mydb.categories
                        (name, slug, parent_id, sort_order, image_url,
                         is_verified, verified_by_user_id, verified_at)
                    VALUES ($1, $2, $3, $4, '', TRUE, $5, NOW())
                    RETURNING *
                """
                try:
                    row = await conn.fetchrow(
                        query, name, slug, parent_id, sort_order, admin_user_id
                    )
                except asyncpg.UniqueViolationError as e:
                    if 'slug' in str(e):
                        raise CategoryExists(f"Slug '{slug}' уже используется")
                    elif 'name' in str(e):
                        raise CategoryExists(f"Имя '{name}' уже используется")
                    raise CategoryExists("Категория с такими параметрами уже существует")

                new_cat = dict(row)

                if group_ids:
                    await conn.execute(
                        "UPDATE mydb.productgroup SET category_id = $1 WHERE id = ANY($2::int[])",
                        new_cat["id"], group_ids,
                    )

                await self._log_audit(
                    conn, action="create", category_id=new_cat["id"],
                    category_name=new_cat["name"], actor=actor,
                    details={"parent_id": parent_id, "replaced_id": rejected_id},
                )

                return {
                    "new_category": new_cat,
                    "product_group_ids": group_ids,
                    "product_ids": product_ids,
                }
