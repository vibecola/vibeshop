"""Живая проверка NEC-590: имена характеристик — ключ, соответствия, единицы.

Правила живут в базе (ключ `mydb.attr_value_key`, уникальный индекс по имени,
таблица соответствий имён, пересчёт `mydb.attr_convert_value`) и в SQL
разрешителя, поэтому проверяются на настоящей базе. Всё в одной транзакции с
откатом: миграции применяются внутри неё, если их ещё нет, и локальная база
после прогона остаётся какой была.

Пароль читается из `secrets/` в корне монорепо напрямую, как в
`test_attribute_values_dedup_integration.py`.
"""

import uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from app.config import settings
from app.database import init_db
from app.exceptions import AttributeExists
from app.models.attributes import AttributeCreate, AttributeType, AttributeUpdate
from app.repositories.attribute_name_mappings import AttributeNameMappingRepository as Names
from app.repositories.attributes import AttributeRepository
from app.repositories.products import ProductRepository

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

_ROOT = Path(__file__).resolve().parents[1]
_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"
_MIGRATIONS = _ROOT / "migrations"


def _secret(filename: str, fallback: str) -> str:
    path = _REPO_SECRETS / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return fallback


def _sql(name: str) -> str:
    return (_MIGRATIONS / name).read_text(encoding="utf-8")


class _ConnAsPool:
    """Репозитории ходят в `self.pool`; здесь это соединение теста."""

    def __init__(self, conn: asyncpg.Connection):
        self._conn = conn

    async def fetchrow(self, *a):
        return await self._conn.fetchrow(*a)

    async def fetchval(self, *a):
        return await self._conn.fetchval(*a)

    @asynccontextmanager
    async def acquire(self):
        yield self._conn


@pytest_asyncio.fixture
async def conn():
    try:
        c = await asyncpg.connect(
            host=settings.DB_HOST,
            port=settings.DB_PORT,
            user=_secret("db_user.txt", settings.DB_USER),
            password=_secret("db_password.txt", settings.DB_PASSWORD),
            database=_secret("db_name.txt", settings.DB_NAME),
        )
    except (OSError, asyncpg.PostgresError) as e:
        pytest.skip(f"нет локальной БД: {e}")
    await init_db(c)
    tx = c.transaction()
    await tx.start()
    try:
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def _names_merged(c: asyncpg.Connection) -> bool:
    return await c.fetchval("SELECT to_regclass('mydb.uq_attributes_name_key') IS NOT NULL")


async def _apply(c: asyncpg.Connection) -> None:
    if not await c.fetchval("SELECT to_regprocedure('mydb.attr_value_key(text)') IS NOT NULL"):
        await c.execute(_sql("182_attribute_values_case_insensitive.sql"))
    if not await c.fetchval("SELECT to_regclass('mydb.attribute_value_mappings') IS NOT NULL"):
        await c.execute(_sql("183_attribute_value_mappings.sql"))
    if not await _names_merged(c):
        await c.execute(_sql("197_attributes_name_key.sql"))
    if not await c.fetchval("SELECT to_regclass('mydb.attribute_name_mappings') IS NOT NULL"):
        await c.execute(_sql("198_attribute_name_mappings.sql"))


def _tag() -> str:
    return uuid.uuid4().hex[:8]


async def _attribute(c, name: str, value_type: str = "text", unit: str | None = None) -> int:
    return await c.fetchval(
        "INSERT INTO mydb.attributes (name, value_type, unit) VALUES ($1, $2, $3) RETURNING id",
        name, value_type, unit,
    )


async def _value(c, aid: int, display: str) -> int:
    return await c.fetchval(
        "INSERT INTO mydb.attribute_values (attribute_id, display_value) VALUES ($1, $2) RETURNING id",
        aid, display,
    )


async def _link(c, product_id: int, value_id: int, source: str = "import") -> None:
    await c.execute(
        "INSERT INTO mydb.product_attributes (product_id, attribute_value_id, source) VALUES ($1, $2, $3)",
        product_id, value_id, source,
    )


async def _products(c, n: int = 3) -> list[int]:
    rows = await c.fetch("SELECT id FROM mydb.products WHERE deleted_at IS NULL ORDER BY id LIMIT $1", n)
    if len(rows) < n:
        pytest.skip("в локальной базе мало товаров")
    return [r["id"] for r in rows]


async def _important(c, aid: int) -> int:
    """Поставить характеристику в набор категории: так она становится «нашей»."""
    category_id = await c.fetchval("SELECT id FROM mydb.categories ORDER BY id LIMIT 1")
    await c.execute(
        "INSERT INTO mydb.category_attributes (category_id, attribute_id) VALUES ($1, $2)", category_id, aid
    )
    return category_id


async def _product_values(c, product_id: int, aid: int) -> list[str]:
    rows = await c.fetch(
        """
        SELECT av.display_value FROM mydb.product_attributes pa
          JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
         WHERE pa.product_id = $1 AND av.attribute_id = $2
         ORDER BY 1
        """,
        product_id, aid,
    )
    return [r["display_value"] for r in rows]


async def _attribute_id(c, name: str) -> int | None:
    return await c.fetchval(
        "SELECT id FROM mydb.attributes WHERE mydb.attr_value_key(name) = mydb.attr_value_key($1)", name
    )


# ── миграция 197 ────────────────────────────────────────────────────────────


async def test_migration_merges_name_variants(conn):
    if await _names_merged(conn):
        pytest.skip("миграция 197 уже в локальной базе: засеять дубли не даст индекс")
    if not await conn.fetchval("SELECT to_regprocedure('mydb.attr_value_key(text)') IS NOT NULL"):
        await conn.execute(_sql("182_attribute_values_case_insensitive.sql"))
    if not await conn.fetchval("SELECT to_regclass('mydb.attribute_value_mappings') IS NOT NULL"):
        await conn.execute(_sql("183_attribute_value_mappings.sql"))
    p1, p2, p3 = await _products(conn)
    t = _tag()

    # Больше всего товаров у написания импорта; лучшее написание — у другого.
    proper = await _attribute(conn, f"Мощность {t}, Вт")
    lowered = await _attribute(conn, f"Мощность {t}, вт")
    loud = await _attribute(conn, f"  МОЩНОСТЬ  {t}, ВТ ")
    v_proper_10 = await _value(conn, proper, "10")
    v_lowered_10 = await _value(conn, lowered, "10")
    v_lowered_20 = await _value(conn, lowered, "20")
    v_loud_30 = await _value(conn, loud, "30")
    await _link(conn, p1, v_proper_10)
    await _link(conn, p1, v_lowered_10)     # у товара оба «10» — останется одна связь
    await _link(conn, p2, v_lowered_10)
    await _link(conn, p3, v_lowered_20)
    await _link(conn, p3, v_loud_30)
    group_id = await conn.fetchval(
        "SELECT group_id FROM mydb.products WHERE id = $1", p1
    )
    await conn.execute(
        "INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id) VALUES ($1, $2)"
        " ON CONFLICT DO NOTHING",
        group_id, proper,
    )

    # Набранная в категории остаётся, хотя товаров у неё нет.
    ours = await _attribute(conn, f"Форма {t}", "enum")
    theirs = await _attribute(conn, f"ФОРМА {t}")
    category_id = await _important(conn, ours)
    v_theirs = await _value(conn, theirs, "Круг")
    await _link(conn, p1, v_theirs)

    await conn.execute(_sql("197_attributes_name_key.sql"))

    left = await conn.fetch(
        "SELECT id, name FROM mydb.attributes WHERE id = ANY($1::int[])", [proper, lowered, loud]
    )
    # Остаётся та, где больше товаров, но в лучшем написании группы.
    assert [(r["id"], r["name"]) for r in left] == [(lowered, f"Мощность {t}, Вт")]
    assert await _product_values(conn, p1, lowered) == ["10"]
    assert await _product_values(conn, p2, lowered) == ["10"]
    assert await _product_values(conn, p3, lowered) == ["20", "30"]
    # Значение с тем же ключом склеено, остальные переехали со своим id.
    assert await conn.fetchval("SELECT attribute_id FROM mydb.attribute_values WHERE id = $1", v_loud_30) == lowered
    assert await conn.fetchval("SELECT 1 FROM mydb.attribute_values WHERE id = $1", v_proper_10) is None
    assert await conn.fetchval(
        "SELECT attribute_id FROM mydb.productgroup_variation_attributes"
        " WHERE productgroup_id = $1 AND attribute_id = $2",
        group_id, lowered,
    ) == lowered

    merged = {r["loser_id"]: r for r in await conn.fetch(
        "SELECT * FROM mydb.attribute_merges WHERE loser_id = ANY($1::int[])", [proper, loud, theirs]
    )}
    assert merged[proper]["keeper_id"] == lowered
    assert merged[proper]["loser_name"] == f"Мощность {t}, Вт"
    assert merged[proper]["value_ids"] == [v_proper_10]
    assert merged[proper]["productgroup_ids"] == [group_id]
    assert merged[loud]["loser_name"] == f"  МОЩНОСТЬ  {t}, ВТ "
    value_merge = await conn.fetchrow(
        "SELECT * FROM mydb.attribute_value_merges WHERE loser_id = $1", v_proper_10
    )
    assert value_merge["keeper_id"] == v_lowered_10 and value_merge["product_ids"] == [p1]

    # «Форма» из набора категории сохранила имя и тип, значения «ФОРМЫ» у неё.
    row = await conn.fetchrow("SELECT name, value_type FROM mydb.attributes WHERE id = $1", ours)
    assert (row["name"], row["value_type"]) == (f"Форма {t}", "enum")
    assert await conn.fetchval("SELECT 1 FROM mydb.attributes WHERE id = $1", theirs) is None
    assert await _product_values(conn, p1, ours) == ["Круг"]
    assert merged[theirs]["keeper_id"] == ours
    assert await conn.fetchval(
        "SELECT count(*) FROM mydb.category_attributes WHERE category_id = $1 AND attribute_id = $2",
        category_id, ours,
    ) == 1

    # Во всей базе не осталось двух характеристик с одним ключом.
    dups = await conn.fetchval(
        "SELECT count(*) FROM (SELECT 1 FROM mydb.attributes"
        " GROUP BY mydb.attr_value_key(name) HAVING count(*) > 1) d"
    )
    assert dups == 0
    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await _attribute(conn, f"МОЩНОСТЬ {t}, вт")


# ── пути записи имён ────────────────────────────────────────────────────────


async def test_cabinet_and_import_find_name_ignoring_case_spaces_and_yo(conn):
    await _apply(conn)
    t = _tag()
    aid = await _attribute(conn, f"Объём {t}, Л")

    ids = await ProductRepository._resolve_attributes(conn, {f"  объем   {t}, л ": "5"})
    bulk = await ProductRepository.resolve_attributes_bulk(
        conn, {(f"ОБЪЁМ {t}, Л", "5"), (f"Объем {t}, л", "7")}
    )

    assert await conn.fetchval("SELECT attribute_id FROM mydb.attribute_values WHERE id = $1", ids[0]) == aid
    assert bulk[(f"ОБЪЁМ {t}, Л", "5")] == ids
    count = await conn.fetchval(
        "SELECT count(*) FROM mydb.attributes WHERE mydb.attr_value_key(name) = mydb.attr_value_key($1)",
        f"объем {t}, л",
    )
    assert count == 1
    assert await conn.fetchval("SELECT count(*) FROM mydb.attribute_values WHERE attribute_id = $1", aid) == 2


async def test_import_batch_folds_new_name_variants_into_one(conn):
    await _apply(conn)
    t = _tag()

    result = await ProductRepository.resolve_attributes_bulk(
        conn, {(f"Новая {t}", "а"), (f"новая  {t} ", "б"), (f"НОВАЯ {t}", "в")}
    )

    attribute_ids = await conn.fetch(
        "SELECT DISTINCT attribute_id FROM mydb.attribute_values WHERE id = ANY($1::int[])",
        [ids[0] for ids in result.values()],
    )
    assert len(attribute_ids) == 1
    name = await conn.fetchval("SELECT name FROM mydb.attributes WHERE id = $1", attribute_ids[0]["attribute_id"])
    assert name == name.strip() and "  " not in name


async def test_variation_axis_names_resolve_by_key(conn):
    await _apply(conn)
    t = _tag()
    aid = await _attribute(conn, f"Размер {t}")
    repo = ProductRepository(_ConnAsPool(conn))

    result = await repo.get_or_create_attribute_ids_by_names([f"РАЗМЕР  {t}", f"Оттенок {t}"])

    assert result[f"РАЗМЕР  {t}"] == aid
    assert result[f"Оттенок {t}"] == await _attribute_id(conn, f"оттенок {t}")


async def test_admin_refuses_name_variant_on_create_and_rename(conn):
    await _apply(conn)
    t = _tag()
    await _attribute(conn, f"Материал {t}")
    other = await _attribute(conn, f"Другая {t}")
    repo = AttributeRepository(_ConnAsPool(conn))

    with pytest.raises(AttributeExists):
        async with conn.transaction():
            await repo.create(AttributeCreate(name=f" МАТЕРИАЛ  {t}", value_type=AttributeType.TEXT))
    with pytest.raises(AttributeExists):
        async with conn.transaction():
            await repo.update(other, AttributeUpdate(name=f"материал {t}"))
    created = await repo.create(AttributeCreate(name=f"  Свежая   {t} ", value_type=AttributeType.TEXT))
    assert created["name"] == f"Свежая {t}"


# ── функции пересчёта ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, factor, unit, expected",
    [
        ("45", 10, "см", "450"),
        ("45,5", 10, "см", "455"),
        ("45 см", 10, "см", "450"),
        ("45 СМ", 10, "см", "450"),
        ("1.20", 1000, "м", "1200"),
        ("600", 1, None, "600"),
        ("600,0", 1, "мм", "600"),
        ("2500", "0.001", "г", "2.5"),
        ("45-60", 10, "см", None),
        ("45x30", 10, "см", None),
        ("около 40", 10, "см", None),
    ],
)
async def test_convert_value(conn, raw, factor, unit, expected):
    await _apply(conn)
    got = await conn.fetchval(
        "SELECT mydb.attr_convert_value($1, $2::numeric, $3)", raw, Decimal(str(factor)), unit
    )
    assert got == expected


# ── решение об имени ────────────────────────────────────────────────────────


async def test_map_converts_units_and_keeps_what_cannot_be_converted(conn):
    await _apply(conn)
    p1, p2, p3 = await _products(conn)
    t = _tag()
    ours = await _attribute(conn, f"Ширина {t}", "number", "мм")
    await _important(conn, ours)
    existing = await _value(conn, ours, "450")
    await _link(conn, p2, existing)                     # у товара наше значение уже стоит
    theirs = await _attribute(conn, f"Ширина {t} (см)")
    v45 = await _value(conn, theirs, "45")
    v455 = await _value(conn, theirs, "45,5")
    v_range = await _value(conn, theirs, "40-50")
    await _link(conn, p1, v45)
    await _link(conn, p2, v45, "enrichment")
    await _link(conn, p3, v455)
    await _link(conn, p1, v_range)

    touched = await Names.decide(conn, theirs, "map", ours, None, "см", "ai")

    assert sorted(pid for _, pid in touched) == sorted([p1, p2, p3])
    assert await _product_values(conn, p1, ours) == ["450"]
    assert await _product_values(conn, p2, ours) == ["450"]
    assert await _product_values(conn, p3, ours) == ["455"]
    # Число записано числом.
    assert await conn.fetchval(
        "SELECT numeric_value FROM mydb.attribute_values WHERE attribute_id = $1 AND display_value = '455'", ours
    ) == Decimal("455")
    # Диапазон в миллиметры не пересчитать: он остался под именем поставщика.
    assert await _product_values(conn, p1, theirs) == ["40-50"]
    left = await conn.fetch("SELECT id FROM mydb.attribute_values WHERE attribute_id = $1", theirs)
    assert [r["id"] for r in left] == [v_range]
    mapping = await conn.fetchrow(
        "SELECT * FROM mydb.attribute_name_mappings WHERE raw_key = mydb.attr_value_key($1)", f"Ширина {t} (см)"
    )
    assert (mapping["action"], mapping["attribute_id"], mapping["factor"], mapping["source_unit"]) == (
        "map", ours, Decimal(10), "см",
    )
    assert (mapping["decided_by"], mapping["product_count"]) == ("ai", 3)
    # Запись для отмены — объект, а не строка с JSON внутри.
    assert await conn.fetchval(
        "SELECT jsonb_typeof(undo) FROM mydb.attribute_name_mappings WHERE id = $1", mapping["id"]
    ) == "object"

    # Следующий фид: то же имя пишется под нашу характеристику, в миллиметрах.
    bulk = await ProductRepository.resolve_attributes_bulk(
        conn, {(f"ширина {t} (СМ)", "60"), (f"Ширина {t} (см)", "45"), (f"Ширина {t} (см)", "10-20")}
    )
    assert bulk[(f"Ширина {t} (см)", "45")] == [existing]
    new_value = await conn.fetchrow(
        "SELECT attribute_id, display_value, numeric_value FROM mydb.attribute_values WHERE id = $1",
        bulk[(f"ширина {t} (СМ)", "60")][0],
    )
    assert tuple(new_value) == (ours, "600", Decimal(600))
    assert await conn.fetchval(
        "SELECT attribute_id FROM mydb.attribute_values WHERE id = $1", bulk[(f"Ширина {t} (см)", "10-20")][0]
    ) == theirs
    # И кабинет идёт той же дорогой.
    assert await ProductRepository._resolve_attributes(conn, {f"Ширина {t} (см)": "45"}) == [existing]


async def test_map_synonym_moves_values_and_removes_supplier_attribute(conn):
    await _apply(conn)
    p1, p2, _ = await _products(conn)
    t = _tag()
    ours = await _attribute(conn, f"Цвет {t}", "enum")
    await _important(conn, ours)
    red = await _value(conn, ours, "Красный")
    theirs = await _attribute(conn, f"Цвет изделия {t}")
    v_red = await _value(conn, theirs, "красный")
    v_blue = await _value(conn, theirs, "Синий")
    await _link(conn, p1, v_red)
    await _link(conn, p2, v_blue)
    group_id = await conn.fetchval("SELECT group_id FROM mydb.products WHERE id = $1", p1)
    await conn.execute(
        "INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id) VALUES ($1, $2)",
        group_id, theirs,
    )

    touched = await Names.decide(conn, theirs, "map", ours, None, None, "human")

    assert sorted(pid for _, pid in touched) == sorted([p1, p2])
    # Значение с тем же ключом — наша строка, а не вторая.
    assert await conn.fetchval(
        "SELECT attribute_value_id FROM mydb.product_attributes pa"
        "  JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id"
        " WHERE pa.product_id = $1 AND av.attribute_id = $2",
        p1, ours,
    ) == red
    assert await _product_values(conn, p2, ours) == ["Синий"]
    assert await conn.fetchval("SELECT 1 FROM mydb.attributes WHERE id = $1", theirs) is None
    assert await conn.fetchval(
        "SELECT count(*) FROM mydb.productgroup_variation_attributes"
        " WHERE productgroup_id = $1 AND attribute_id = $2",
        group_id, ours,
    ) == 1
    # Ось вариаций с именем поставщика встаёт на нашу характеристику.
    repo = ProductRepository(_ConnAsPool(conn))
    assert await repo.get_or_create_attribute_ids_by_names([f"Цвет изделия {t}"]) == {
        f"Цвет изделия {t}": ours
    }
    # Значение не числовой характеристики не трогается: «2,50» остаётся «2,50».
    bulk = await ProductRepository.resolve_attributes_bulk(conn, {(f"Цвет изделия {t}", "2,50")})
    assert await conn.fetchval(
        "SELECT display_value FROM mydb.attribute_values WHERE id = $1", bulk[(f"Цвет изделия {t}", "2,50")][0]
    ) == "2,50"


async def test_undo_returns_supplier_attribute_values_and_links(conn):
    await _apply(conn)
    p1, p2, _ = await _products(conn)
    t = _tag()
    ours = await _attribute(conn, f"Высота {t}", "number", "мм")
    await _important(conn, ours)
    had = await _value(conn, ours, "100")
    await _link(conn, p2, had)                          # стояло до решения — должно остаться
    theirs = await _attribute(conn, f"Высота {t}, см")
    v10 = await _value(conn, theirs, "10")
    v20 = await _value(conn, theirs, "20")
    await _link(conn, p1, v20, "enrichment")
    await _link(conn, p2, v10)
    group_id = await conn.fetchval("SELECT group_id FROM mydb.products WHERE id = $1", p1)
    await conn.execute(
        "INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id) VALUES ($1, $2)",
        group_id, theirs,
    )
    await Names.decide(conn, theirs, "map", ours, Decimal(10), "см", "human")
    assert await conn.fetchval("SELECT 1 FROM mydb.attributes WHERE id = $1", theirs) is None
    mapping_id = await conn.fetchval(
        "SELECT id FROM mydb.attribute_name_mappings WHERE attribute_id = $1", ours
    )

    touched = await Names.undo(conn, mapping_id)

    assert sorted(pid for _, pid in touched) == sorted([p1, p2])
    # Характеристика вернулась под своим id, значения и связи — как были.
    assert await conn.fetchval("SELECT name FROM mydb.attributes WHERE id = $1", theirs) == f"Высота {t}, см"
    assert await _product_values(conn, p1, theirs) == ["20"]
    assert await _product_values(conn, p2, theirs) == ["10"]
    assert await conn.fetchval(
        "SELECT pa.source FROM mydb.product_attributes pa"
        "  JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id"
        " WHERE pa.product_id = $1 AND av.attribute_id = $2",
        p1, theirs,
    ) == "enrichment"
    # Добавленное решением снято, стоявшее до него — нет.
    assert await _product_values(conn, p1, ours) == []
    assert await _product_values(conn, p2, ours) == ["100"]
    assert await conn.fetchval("SELECT count(*) FROM mydb.attribute_name_mappings WHERE id = $1", mapping_id) == 0
    axes = await conn.fetch(
        "SELECT attribute_id FROM mydb.productgroup_variation_attributes"
        " WHERE productgroup_id = $1 AND attribute_id = ANY($2::int[])",
        group_id, [ours, theirs],
    )
    assert [r["attribute_id"] for r in axes] == [theirs]
    # Имя снова пишется само под себя.
    ids = await ProductRepository._resolve_attributes(conn, {f"Высота {t}, см": "30"})
    assert await conn.fetchval("SELECT attribute_id FROM mydb.attribute_values WHERE id = $1", ids[0]) == theirs


async def test_undo_reads_record_written_as_string_and_migration_unwraps_it(conn):
    """Первые решения на проде записали `undo` строкой внутри jsonb."""
    await _apply(conn)
    p1, _, _ = await _products(conn)
    t = _tag()
    ours = await _attribute(conn, f"Диаметр {t}", "number", "мм")
    await _important(conn, ours)
    theirs = await _attribute(conn, f"Диаметр {t}, мм")
    await _link(conn, p1, await _value(conn, theirs, "50"))
    await Names.decide(conn, theirs, "map", ours, None, None, "human")
    mapping_id = await conn.fetchval("SELECT id FROM mydb.attribute_name_mappings WHERE attribute_id = $1", ours)
    await conn.execute(
        "UPDATE mydb.attribute_name_mappings SET undo = to_jsonb(undo::text) WHERE id = $1", mapping_id
    )
    assert await conn.fetchval(
        "SELECT jsonb_typeof(undo) FROM mydb.attribute_name_mappings WHERE id = $1", mapping_id
    ) == "string"

    sp = conn.transaction()
    await sp.start()
    await Names.undo(conn, mapping_id)
    assert await _product_values(conn, p1, theirs) == ["50"]
    await sp.rollback()

    await conn.execute(_sql("199_attribute_name_mappings_undo_object.sql"))
    assert await conn.fetchval(
        "SELECT jsonb_typeof(undo) FROM mydb.attribute_name_mappings WHERE id = $1", mapping_id
    ) == "object"
    await Names.undo(conn, mapping_id)
    assert await _product_values(conn, p1, theirs) == ["50"]


async def test_decide_refusals(conn):
    await _apply(conn)
    t = _tag()
    ours = await _attribute(conn, f"Вес {t}", "number", "кг")
    await _important(conn, ours)
    theirs = await _attribute(conn, f"Вес {t}, фунт")
    other = await _attribute(conn, f"Масса {t}")

    async def refused(*args) -> str:
        with pytest.raises(ValueError) as e:
            async with conn.transaction():
                await Names.decide(conn, *args)
        return str(e.value)

    assert "наборах категорий" in await refused(ours, "keep", None, None, None, "human")
    assert "к самой себе" in await refused(theirs, "map", theirs, None, None, "human")
    assert "Укажите" in await refused(theirs, "map", None, None, None, "human")
    # Незнакомая единица без множителя — не гадаем.
    assert "укажите множитель" in await refused(theirs, "map", ours, None, "фунт", "human")
    assert "Неизвестное действие" in await refused(theirs, "delete", None, None, None, "human")
    with pytest.raises(LookupError):
        await Names.decide(conn, 2_000_000_000, "skip", None, None, None, "human")

    await Names.decide(conn, theirs, "map", ours, Decimal("0.4536"), "фунт", "human")
    # Сведённое имя — не цель для другого и не решается второй раз.
    await _attribute(conn, f"Вес {t}, фунт")            # имя вернулось бы только мимо записи
    again = await _attribute_id(conn, f"Вес {t}, фунт")
    assert "уже есть решение" in await refused(again, "keep", None, None, None, "human")
    assert "сама сведена" in await refused(other, "map", again, None, None, "human")


async def test_queue_shows_undecided_supplier_names(conn):
    await _apply(conn)
    p1, p2, _ = await _products(conn)
    t = _tag()
    ours = await _attribute(conn, f"Глубина {t}", "number", "мм")
    await _important(conn, ours)
    await _link(conn, p1, await _value(conn, ours, "300"))
    theirs = await _attribute(conn, f"Глубина {t} (см)")
    await _link(conn, p1, await _value(conn, theirs, "30"))
    await _link(conn, p2, await _value(conn, theirs, "40"))
    separate = await _attribute(conn, f"Глубина {t} ниши")
    await _link(conn, p1, await _value(conn, separate, "5"))
    unsure = await _attribute(conn, f"Глубина {t} посадки")
    await _link(conn, p1, await _value(conn, unsure, "7"))

    async def queue(include_skipped: bool) -> dict[int, dict]:
        rows = await Names.queue(
            conn, include_skipped=include_skipped, search=f"ГЛУБИНА  {t}", limit=50, offset=0
        )
        return {r["attribute_id"]: r for r in rows}

    before = await queue(False)
    # Наша характеристика в очередь имён не попадает.
    assert set(before) == {theirs, separate, unsure}
    assert before[theirs]["product_count"] == 2 and before[theirs]["value_count"] == 2
    assert {v["display_value"] for v in before[theirs]["values"]} == {"30", "40"}

    await Names.decide(conn, separate, "keep", None, None, None, "ai")
    await Names.decide(conn, unsure, "skip", None, None, None, "ai")
    await Names.decide(conn, theirs, "map", ours, None, "см", "ai")

    assert set(await queue(False)) == set()
    # «Не уверена» видит человек; «отдельное свойство» и сведённое — никто.
    after = await queue(True)
    assert set(after) == {unsure} and after[unsure]["skipped"] is True
    # Отдельное свойство пишется само под себя.
    ids = await ProductRepository._resolve_attributes(conn, {f"Глубина {t} ниши": "5"})
    assert await conn.fetchval("SELECT attribute_id FROM mydb.attribute_values WHERE id = $1", ids[0]) == separate

    canon = {c["id"]: c for c in await Names.canon(conn)}
    assert canon[ours]["unit"] == "мм"
    mappings = await Names.mappings(conn, ours)
    assert [(m["raw_name"], m["action"], m["attribute_name"]) for m in mappings] == [
        (f"Глубина {t} (см)", "map", f"Глубина {t}")
    ]
