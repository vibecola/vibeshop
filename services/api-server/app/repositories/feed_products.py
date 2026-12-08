"""SQL товарной ленты: каталог для кэша, карточки страницы, факты заполненности.

Публичность повторяет typesense/visibility.product_is_public вместе с условием
живого владельца из typesense/sync._PRODUCT_QUERY: товар опубликован, компания
опубликована и верифицирована, аккаунт компании не удалён, категория товара
верифицирована, группа и товар не удалены. Текст продублирован, а не
импортирован из typesense/sync.py: репозиторий не должен зависеть от модуля
синхронизации индекса.

Сверх публичности лента отсекает то, что нельзя показать плиткой:
  - товар без единой фотографии (на проде таких нет — это защита от мусорного
    импорта, в дев-базе их треть);
  - непокупаемый товар (quantity = 0) — та же формула in_stock, по которой
    покупаемость считает весь остальной код: NULL («под заказ») остаётся.

Скидка — не отсечка, а признак строки каталога (has_discount), по которому
отбор фильтрует ленту «только со скидкой».

Пул кандидатов здесь больше не собирается: один запрос отдаёт весь
показываемый каталог узкими строками (без описаний и картинок), а отбор
раздела делает services/feed/product_catalog.py по копии в памяти. Запрос идёт
раз в FEED_PRODUCTS_CATALOG_TTL_SECONDS из фонового
цикла, а не на каждую первую страницу.
"""
from __future__ import annotations

import asyncpg

from app.models.feed_products import ProductCardRows, ProductFacts
from app.repositories.feed import FeedRepository

_PUBLIC_SQL = """
    p.deleted_at IS NULL
    AND pg.deleted_at IS NULL
    AND p.is_published
    AND c.is_published
    AND c.is_verified
    AND cat.is_verified
    AND NOT EXISTS (
        SELECT 1 FROM mydb.users u
        WHERE u.id = c.user_id AND u.deleted_at IS NOT NULL
    )
"""

# Что нельзя показать плиткой.
_FEEDABLE_SQL = """
    AND (p.quantity IS NULL OR p.quantity > 0)
    AND EXISTS (SELECT 1 FROM mydb.product_images pim WHERE pim.product_id = p.id)
"""

# Та же формула, что has_discount в документе Typesense (typesense/indexer.py):
# старая цена выше текущей, пустая цена — ноль. Не discount_percent: это
# производное поле, и фильтр по нему разошёлся бы с фасетом поиска.
_DISCOUNT_SQL = "(p.old_price IS NOT NULL AND p.old_price > COALESCE(p.price, 0))"

# Весь показываемый каталог узкими строками — для кэша в памяти. Города
# компаний идут отдельным запросом (_COMPANY_CITIES_SQL): фильтр по городу
# применяется уже в памяти, под каждый запрос свой.
_CATALOG_SQL = f"""
    SELECT p.id,
           p.created_at,
           pg.company_id,
           pg.category_id,
           c.priority_rank,
           c.is_nationwide,
           {_DISCOUNT_SQL} AS has_discount,
           (p.feed_featured_at IS NOT NULL) AS is_featured,
           COALESCE(fs.quality_score, 0)::float8 AS quality_score,
           COALESCE(fs.impressions_30d, 0)       AS impressions_30d,
           COALESCE(fs.views_30d, 0)             AS views_30d,
           COALESCE(fs.cart_30d, 0)              AS cart_30d
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    JOIN mydb.companies c ON c.id = pg.company_id
    JOIN mydb.categories cat ON cat.id = pg.category_id
    LEFT JOIN mydb.feed_object_stats fs
           ON fs.entity_type = 'product' AND fs.entity_id = p.id
    WHERE {_PUBLIC_SQL}
      {_FEEDABLE_SQL}
"""

_COMPANY_CITIES_SQL = "SELECT company_id, city_id FROM mydb.city_company"

# Близость категорий к разделу — для раскладки по компаниям
# (services/feed/company_layout.py): (ранг, глубина), меньше — ближе.
#
# Категория: ранг 0, глубина — сколько шагов вниз от открытой категории.
#
# Комната привязана к категориям, но товар может лежать в их подкатегории:
# Typesense фильтровал по массиву предков товара, то есть поддерево включалось
# само. В SQL его раскрываем рекурсивно, иначе листинг комнаты потеряет товары
# вложенных категорий. Ранг — место категории в ручном порядке комнаты
# (room_categories.sort_order, затем имя, как в выдаче категорий комнаты);
# подкатегория, достижимая из двух корней, берёт ближний.
_CATEGORY_RELEVANCE_SQL = """
    WITH RECURSIVE tree AS (
        SELECT id, 0 AS depth FROM mydb.categories WHERE id = $1
        UNION ALL
        SELECT c.id, t.depth + 1 FROM mydb.categories c JOIN tree t ON c.parent_id = t.id
    )
    SELECT id, 0 AS rank, min(depth) AS depth FROM tree GROUP BY id
"""

_ROOM_RELEVANCE_SQL = """
    WITH RECURSIVE seed AS (
        SELECT rc.category_id AS id,
               (row_number() OVER (ORDER BY rc.sort_order, c.name, c.id) - 1)::int AS rank
        FROM mydb.room_categories rc
        JOIN mydb.categories c ON c.id = rc.category_id
        WHERE rc.room_id = $1
    ),
    tree AS (
        SELECT id, rank, 0 AS depth FROM seed
        UNION
        SELECT c.id, t.rank, t.depth + 1 FROM mydb.categories c JOIN tree t ON c.parent_id = t.id
    )
    SELECT DISTINCT ON (id) id, rank, depth FROM tree ORDER BY id, rank, depth
"""

# Длины текстов без краевых пробелов: приложение считает поле пустым по
# trim().isNotEmpty, и поле из одного пробела не должно гасить старое описание,
# которое покупатель ещё видит (services/feed/product_quality.py).
_FACTS_SELECT = """
    SELECT
        p.id,
        length(btrim(COALESCE(p.description, '')))::int AS description_len,
        (SELECT count(*) FROM mydb.product_images x WHERE x.product_id = p.id)::int AS image_count,
        (SELECT count(*) FROM mydb.product_attributes x WHERE x.product_id = p.id)::int AS attribute_count,
        (p.brand IS NOT NULL AND btrim(p.brand) <> '') AS has_brand,
        length(btrim(COALESCE(p.about_product, '')))::int AS about_len,
        length(btrim(COALESCE(p.equipment, '')))::int AS equipment_len,
        length(btrim(COALESCE(p.warranty, '')))::int AS warranty_len,
        length(btrim(COALESCE(p.extra_info, '')))::int AS extra_info_len,
        (p.price IS NOT NULL AND p.price > 0) AS has_price
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    WHERE p.deleted_at IS NULL
      AND pg.deleted_at IS NULL
"""

_PUBLIC_IDS_SQL = f"""
    SELECT p.id
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    JOIN mydb.companies c ON c.id = pg.company_id
    JOIN mydb.categories cat ON cat.id = pg.category_id
    WHERE {_PUBLIC_SQL}
"""


# Карточка страницы — четыре запроса на страницу, а не четыре на товар:
# get_product_by_id делает столько на один товар, и для страницы из двадцати
# это восемьдесят обращений. Блок компании приезжает вместе с товаром
# (короткая форма, без контактов), поэтому отдельного запроса компаний нет.
# Отсечки те же, что у каталога: между снимком (и обновлением кэша) и
# страницей товар мог кончиться на складе — плитку с «нет в наличии» лента
# не показывает.
_CARDS_PRODUCTS_SQL = f"""
    SELECT p.*, pg.category_id, pg.company_id,
           c.name           AS company_name,
           c.about          AS company_about,
           c.logo           AS company_logo,
           c.logo_thumbnail AS company_logo_thumbnail
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    JOIN mydb.companies c ON c.id = pg.company_id
    JOIN mydb.categories cat ON cat.id = pg.category_id
    WHERE p.id = ANY($1::int[])
      AND {_PUBLIC_SQL}
      {_FEEDABLE_SQL}
"""

_CARDS_IMAGES_SQL = """
    SELECT * FROM mydb.product_images
    WHERE product_id = ANY($1::int[])
    ORDER BY product_id, sort_order ASC NULLS LAST, id ASC
"""

# Тот же набор полей, что у ProductRepository.get_attributes: модель атрибута
# в ответе одна, и расхождение в render_type или base_color было бы заметно
# только глазами на экране.
_CARDS_ATTRIBUTES_SQL = """
    SELECT pa.product_id, pa.id, a.id AS attribute_id, a.name AS attribute_name, a.unit AS attribute_unit,
           av.display_value, av.color_hex,
           CASE WHEN a.value_type = 'color' THEN 'color' ELSE 'button' END AS render_type,
           cp.name AS base_color,
           cp.hex_code AS base_color_hex,
           pa.sort_order,
           EXISTS (
               SELECT 1 FROM mydb.productgroup_variation_attributes pgva
               WHERE pgva.productgroup_id = p.group_id AND pgva.attribute_id = a.id
           ) AS is_variation_axis
    FROM mydb.product_attributes pa
    JOIN mydb.products p ON p.id = pa.product_id
    JOIN mydb.attribute_values av ON pa.attribute_value_id = av.id
    JOIN mydb.attributes a ON av.attribute_id = a.id
    LEFT JOIN mydb.color_palette cp ON cp.id = av.base_color_id
    WHERE pa.product_id = ANY($1::int[])
    ORDER BY pa.product_id, pa.sort_order ASC, pa.id ASC
"""

# Варианты — соседи по группе. Один запрос по группам страницы; сам товар из
# своего списка вариантов убирается в источнике.
_CARDS_VARIANTS_SQL = """
    SELECT
        p.group_id,
        p.id,
        p.name,
        pi.thumbnail_url,
        pi.image_url,
        COALESCE(
            jsonb_agg(
                jsonb_build_object(
                    'attr_name', a.name,
                    'render_type', CASE WHEN a.value_type = 'color' THEN 'color' ELSE 'button' END,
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
        ORDER BY sort_order ASC NULLS LAST, id ASC
        LIMIT 1
    ) pi ON true
    LEFT JOIN mydb.productgroup_variation_attributes pgva ON pgva.productgroup_id = p.group_id
    LEFT JOIN mydb.attribute_values av_axis ON av_axis.attribute_id = pgva.attribute_id
    LEFT JOIN mydb.product_attributes pa
        ON pa.product_id = p.id AND pa.attribute_value_id = av_axis.id
    LEFT JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
    LEFT JOIN mydb.attributes a ON a.id = av.attribute_id
    LEFT JOIN mydb.color_palette cp ON cp.id = av.base_color_id
    WHERE p.group_id = ANY($1::int[])
      AND p.deleted_at IS NULL
      AND p.is_published
    GROUP BY p.group_id, p.id, p.name, pi.thumbnail_url, pi.image_url
    ORDER BY p.group_id, p.id
"""


def _facts(row) -> ProductFacts:
    return ProductFacts(
        description_len=int(row["description_len"]),
        image_count=int(row["image_count"]),
        attribute_count=int(row["attribute_count"]),
        has_brand=bool(row["has_brand"]),
        about_len=int(row["about_len"]),
        equipment_len=int(row["equipment_len"]),
        warranty_len=int(row["warranty_len"]),
        extra_info_len=int(row["extra_info_len"]),
        has_price=bool(row["has_price"]),
    )


class ProductFeedRepository(FeedRepository):
    """Наследует upsert'ы признаков: таблица одна на все типы объектов."""

    def __init__(self, pool: asyncpg.Pool):
        super().__init__(pool)

    async def list_feed_catalog(self) -> list[dict]:
        """Все показываемые товары узкими строками — сырьё для кэша каталога."""
        return [dict(r) for r in await self.pool.fetch(_CATALOG_SQL)]

    async def list_company_cities(self) -> list[dict]:
        return [dict(r) for r in await self.pool.fetch(_COMPANY_CITIES_SQL)]

    async def category_relevance(self, category_id: int) -> dict[int, tuple[int, int]]:
        """Поддерево категории: id → (0, глубина). Пусто — категории нет."""
        rows = await self.pool.fetch(_CATEGORY_RELEVANCE_SQL, category_id)
        return {int(r["id"]): (int(r["rank"]), int(r["depth"])) for r in rows}

    async def room_relevance(self, room_id: int) -> dict[int, tuple[int, int]]:
        """Категории комнаты с поддеревьями: id → (место в комнате, глубина)."""
        rows = await self.pool.fetch(_ROOM_RELEVANCE_SQL, room_id)
        return {int(r["id"]): (int(r["rank"]), int(r["depth"])) for r in rows}

    async def get_product_facts(self, product_id: int) -> ProductFacts | None:
        row = await self.pool.fetchrow(_FACTS_SELECT + " AND p.id = $1", product_id)
        return _facts(row) if row else None

    async def list_company_product_facts(self, company_id: int) -> list[tuple[int, ProductFacts]]:
        rows = await self.pool.fetch(_FACTS_SELECT + " AND pg.company_id = $1", company_id)
        return [(int(r["id"]), _facts(r)) for r in rows]

    async def list_all_product_facts(self) -> list[tuple[int, ProductFacts]]:
        rows = await self.pool.fetch(_FACTS_SELECT)
        return [(int(r["id"]), _facts(r)) for r in rows]

    async def list_public_product_ids(self) -> list[int]:
        rows = await self.pool.fetch(_PUBLIC_IDS_SQL)
        return [int(r["id"]) for r in rows]

    async def get_product_cards(self, ids: list[int], *, discount_only: bool = False) -> ProductCardRows:
        """Строки страницы в порядке `ids`.

        Публичность проверяется снова: между снимком и запросом страницы товар
        могли снять с публикации, и отдавать его уже нельзя — он просто
        пропадает из выдачи (позиции остальных при этом не сдвигаются, их
        считает источник по месту id в снимке). В ленте «только со скидкой»
        так же выпадает товар, скидку которого за это время сняли.
        """
        if not ids:
            return ProductCardRows(products=[], images={}, attributes={}, variants_by_group={})
        sql = f"{_CARDS_PRODUCTS_SQL} AND {_DISCOUNT_SQL}" if discount_only else _CARDS_PRODUCTS_SQL
        products = [dict(r) for r in await self.pool.fetch(sql, ids)]
        by_id = {int(p["id"]): p for p in products}
        ordered = [by_id[i] for i in ids if i in by_id]
        present = list(by_id)
        group_ids = sorted({int(p["group_id"]) for p in products})
        images: dict[int, list[dict]] = {}
        for row in await self.pool.fetch(_CARDS_IMAGES_SQL, present):
            images.setdefault(int(row["product_id"]), []).append(dict(row))
        attributes: dict[int, list[dict]] = {}
        for row in await self.pool.fetch(_CARDS_ATTRIBUTES_SQL, present):
            attributes.setdefault(int(row["product_id"]), []).append(dict(row))
        variants: dict[int, list[dict]] = {}
        for row in await self.pool.fetch(_CARDS_VARIANTS_SQL, group_ids):
            variants.setdefault(int(row["group_id"]), []).append(dict(row))
        return ProductCardRows(
            products=ordered, images=images, attributes=attributes, variants_by_group=variants
        )
