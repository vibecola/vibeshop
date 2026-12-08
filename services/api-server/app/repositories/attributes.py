
import asyncpg

from app.exceptions import AttributeExists, AttributeValueExists
from app.models import AttributeCreate, AttributeUpdate, AttributeValueCreate, AttributeValueUpdate
from app.utils.logging import get_logger

logger = get_logger("repositories.attributes")


class AttributeRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ==================== Attributes ====================

    # --- Create ---
    async def create(self, attribute: AttributeCreate) -> asyncpg.Record:
        query = """
            INSERT INTO mydb.attributes (name, value_type, unit, is_filterable, filter_type)
            VALUES (mydb.attr_value_clean($1), $2, $3, $4, $5)
            RETURNING *
        """
        try:
            return await self.pool.fetchrow(
                query,
                attribute.name, attribute.value_type.value, attribute.unit,
                attribute.is_filterable, attribute.filter_type,
            )
        except asyncpg.UniqueViolationError:
            # Уникальность — по ключу mydb.attr_value_key (миграция 197):
            # «МАТЕРИАЛ» при заведённом «Материал» — та же характеристика.
            raise AttributeExists(
                f"Характеристика «{attribute.name.strip()}» уже есть (регистр и пробелы не различаются)"
            )

    # --- Read ---
    async def get_all(
        self,
        limit: int = 50,
        offset: int = 0,
        search: str | None = None,
        is_filterable: bool | None = None,
    ) -> list[asyncpg.Record]:
        conditions = []
        params: list = []
        idx = 1

        if search:
            conditions.append(f"name ILIKE ${idx}")
            params.append(f"%{search}%")
            idx += 1

        if is_filterable is not None:
            conditions.append(f"is_filterable = ${idx}")
            params.append(is_filterable)
            idx += 1

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

        # limit=0 — «отдать всё», а не «отдать ноль строк».
        #
        # Роут объявляет `Query(50, ge=0)`, то есть ноль принимает, и справочник
        # характеристик в админке просил именно его, рассчитывая на отсутствие
        # предела. Подставленный в SQL ноль даёт `LIMIT 0` и пустую выдачу:
        # экран «Характеристики категорий» не находил НИ ОДНОЙ существующей
        # характеристики и предлагал завести новую — ровно то дублирование
        # («Ширина» рядом с «Ширина, мм»), против которого он и сделан.
        #
        # `LIMIT ALL` — это и есть «без предела» в PostgreSQL. Ноль как «отдать
        # ноль строк» не значил ничего полезного, поэтому и сломать этим нечего.
        if limit == 0:
            params.append(offset)
            query = (
                f"SELECT * FROM mydb.attributes {where} "
                f"ORDER BY name LIMIT ALL OFFSET ${idx}"
            )
        else:
            params += [limit, offset]
            query = (
                f"SELECT * FROM mydb.attributes {where} "
                f"ORDER BY name LIMIT ${idx} OFFSET ${idx + 1}"
            )
        return await self.pool.fetch(query, *params)

    async def get_by_id(self, attribute_id: int) -> asyncpg.Record | None:
        query = "SELECT * FROM mydb.attributes WHERE id = $1"
        return await self.pool.fetchrow(query, attribute_id)

    # --- Update ---
    async def update(self, attribute_id: int, attribute: AttributeUpdate) -> asyncpg.Record | None:
        update_data = attribute.model_dump(exclude_unset=True)

        if not update_data:
            return await self.get_by_id(attribute_id)

        # Обработка enum
        if 'value_type' in update_data:
            update_data['value_type'] = update_data['value_type'].value

        fields = [
            f"name = mydb.attr_value_clean(${i+1})" if key == "name" else f"{key} = ${i+1}"
            for i, key in enumerate(update_data.keys())
        ]
        values = list(update_data.values())
        values.append(attribute_id)

        query = f"UPDATE mydb.attributes SET {', '.join(fields)} WHERE id = ${len(values)} RETURNING *"
        try:
            return await self.pool.fetchrow(query, *values)
        except asyncpg.UniqueViolationError:
            raise AttributeExists(
                "Характеристика с таким именем уже есть (регистр и пробелы не различаются)"
            )

    # --- Delete ---
    async def delete(self, attribute_id: int):
        query = "DELETE FROM mydb.attributes WHERE id = $1"
        await self.pool.execute(query, attribute_id)

    # ==================== Attribute Values ====================

    # --- Create ---
    async def create_value(self, value: AttributeValueCreate) -> asyncpg.Record:
        query = """
            INSERT INTO mydb.attribute_values (attribute_id, display_value, color_hex, numeric_value, base_color_id)
            VALUES ($1, mydb.attr_value_clean($2), $3, $4, $5)
            RETURNING *
        """
        try:
            return await self.pool.fetchrow(
                query,
                value.attribute_id, value.display_value, value.color_hex,
                value.numeric_value, value.base_color_id,
            )
        except asyncpg.UniqueViolationError:
            # Уникальность — по ключу mydb.attr_value_key (миграция 182): «дерево»
            # при заведённом «Дерево» — то же значение, а не новое.
            raise AttributeValueExists(
                f"Значение «{value.display_value.strip()}» уже есть у этой характеристики "
                "(регистр и пробелы не различаются)"
            )

    # --- Read ---
    async def get_values(self, attribute_id: int) -> list[asyncpg.Record]:
        query = "SELECT * FROM mydb.attribute_values WHERE attribute_id = $1 ORDER BY id"
        return await self.pool.fetch(query, attribute_id)

    async def get_value_by_id(self, value_id: int) -> asyncpg.Record | None:
        query = "SELECT * FROM mydb.attribute_values WHERE id = $1"
        return await self.pool.fetchrow(query, value_id)

    async def get_values_with_usage(
        self, attribute_id: int, category_id: int | None = None
    ) -> list[asyncpg.Record]:
        """Значения характеристики, отсортированные по числу товаров.

        На этой сортировке стоит весь отбор словаря: у «Стиля» 578 значений, но
        верхние 20 покрывают 80% товаров, а 139 стоят у одного товара каждое.
        Человек читает верхушку, а не пятьсот строк.

        `category_id` сужает счёт до одной полки: у «Цвета» по всему каталогу
        свои лидеры, а у диванов свои, и словарь пишут глядя на ту полку, ради
        которой он и нужен. Считается вся ветка вместе с потомками — иначе у
        узла, который сам товаров не держит, все значения были бы нулевыми.
        """
        query = """
            WITH RECURSIVE branch AS (
                SELECT id FROM mydb.categories WHERE id = $2

                UNION ALL

                SELECT c.id FROM mydb.categories c
                JOIN branch b ON c.parent_id = b.id
            ),
            usage AS (
                -- Считаются связи только этой характеристики. Без фильтра здесь
                -- агрегировались все связи каталога (сотни тысяч строк) ради
                -- одной характеристики, и экран словаря платил за это на каждое
                -- раскрытие.
                SELECT pa.attribute_value_id, count(DISTINCT p.id)::int AS cnt
                FROM mydb.attribute_values own
                JOIN mydb.product_attributes pa ON pa.attribute_value_id = own.id
                JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
                JOIN mydb.productgroup pg ON pg.id = p.group_id AND pg.deleted_at IS NULL
                WHERE own.attribute_id = $1
                  AND ($2::int IS NULL OR pg.category_id IN (SELECT id FROM branch))
                GROUP BY pa.attribute_value_id
            )
            SELECT av.id, av.display_value, av.color_hex, av.numeric_value,
                   av.is_canonical,
                   COALESCE(u.cnt, 0) AS product_count
            FROM mydb.attribute_values av
            LEFT JOIN usage u ON u.attribute_value_id = av.id
            WHERE av.attribute_id = $1
            ORDER BY product_count DESC, av.is_canonical DESC, av.display_value
        """
        return await self.pool.fetch(query, attribute_id, category_id)

    # --- Update ---
    async def update_value(self, value_id: int, value: AttributeValueUpdate) -> int | None:
        fields = []
        values = []
        idx = 1

        if value.display_value is not None:
            fields.append(f"display_value = mydb.attr_value_clean(${idx})")
            values.append(value.display_value)
            idx += 1
        if value.color_hex is not None:
            fields.append(f"color_hex = ${idx}")
            values.append(value.color_hex)
            idx += 1
        if value.numeric_value is not None:
            fields.append(f"numeric_value = ${idx}")
            values.append(value.numeric_value)
            idx += 1
        if value.base_color_id is not None:
            fields.append(f"base_color_id = ${idx}")
            values.append(value.base_color_id)
            idx += 1
        if value.is_canonical is not None:
            fields.append(f"is_canonical = ${idx}")
            values.append(value.is_canonical)
            idx += 1

        if not fields:
            return value_id

        values.append(value_id)
        query = f"UPDATE mydb.attribute_values SET {', '.join(fields)} WHERE id = ${idx} RETURNING id"
        try:
            return await self.pool.fetchval(query, *values)
        except asyncpg.UniqueViolationError:
            raise AttributeValueExists(
                "Такое значение уже есть у этой характеристики (регистр и пробелы не различаются)"
            )

    # --- Delete ---
    async def delete_value(self, value_id: int):
        query = "DELETE FROM mydb.attribute_values WHERE id = $1"
        await self.pool.execute(query, value_id)

    # ==================== Color Palette ====================

    async def get_color_palette(self) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            "SELECT id, name, hex_code, sort_order FROM mydb.color_palette ORDER BY sort_order, name"
        )

    async def get_color_palette_by_id(self, color_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            "SELECT id, name, hex_code, sort_order FROM mydb.color_palette WHERE id = $1", color_id
        )

    async def create_color_palette(self, name: str, hex_code: str, sort_order: int) -> asyncpg.Record:
        return await self.pool.fetchrow(
            "INSERT INTO mydb.color_palette (name, hex_code, sort_order) "
            "VALUES ($1, $2, $3) RETURNING id, name, hex_code, sort_order",
            name, hex_code, sort_order,
        )

    async def update_color_palette(
        self, color_id: int, name: str | None, hex_code: str | None, sort_order: int | None
    ) -> asyncpg.Record | None:
        fields = []
        values = []
        idx = 1
        if name is not None:
            fields.append(f"name = ${idx}")
            values.append(name)
            idx += 1
        if hex_code is not None:
            fields.append(f"hex_code = ${idx}")
            values.append(hex_code)
            idx += 1
        if sort_order is not None:
            fields.append(f"sort_order = ${idx}")
            values.append(sort_order)
            idx += 1
        if not fields:
            return await self.get_color_palette_by_id(color_id)
        values.append(color_id)
        return await self.pool.fetchrow(
            f"UPDATE mydb.color_palette SET {', '.join(fields)} "
            f"WHERE id = ${idx} RETURNING id, name, hex_code, sort_order",
            *values,
        )

    async def delete_color_palette(self, color_id: int) -> None:
        await self.pool.execute("DELETE FROM mydb.color_palette WHERE id = $1", color_id)
