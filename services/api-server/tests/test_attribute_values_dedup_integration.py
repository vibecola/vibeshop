"""Живая проверка NEC-586: значение характеристики уникально мимо регистра и пробелов.

Правило живёт в базе — в функции `mydb.attr_value_key` и уникальном индексе
по ней, — поэтому проверять его моком значило бы проверять мок. Файл идёт под
маркером `integration`.

Всё происходит в одной транзакции, которая в конце откатывается: миграция 182
применяется внутри неё, если в локальной базе её ещё нет, и общая база
разработки после прогона остаётся какой была. Товары берутся существующие —
тест только вешает на них связи со своими значениями.

Пароль читается из `secrets/` в корне монорепо напрямую, как в
`test_category_integrity_integration.py`: conftest подменяет
`app.config._SECRETS_DIR` на несуществующий каталог.
"""

import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from app.config import settings
from app.database import init_db
from app.exceptions import AttributeValueExists
from app.models.attributes import AttributeValueCreate
from app.repositories.attributes import AttributeRepository
from app.repositories.products import ProductRepository

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

_ROOT = Path(__file__).resolve().parents[1]
_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"
_MIGRATION = _ROOT / "migrations" / "182_attribute_values_case_insensitive.sql"
# Запись значений читает и таблицу соответствий (NEC-591), поэтому пути записи
# проверяются на схеме с обеими миграциями.
_MIGRATION_183 = _ROOT / "migrations" / "183_attribute_value_mappings.sql"


def _secret(filename: str, fallback: str) -> str:
    path = _REPO_SECRETS / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return fallback


class _ConnAsPool:
    """AttributeRepository ходит в `self.pool`; здесь это соединение теста."""

    def __init__(self, conn: asyncpg.Connection):
        self._conn = conn

    async def fetchrow(self, *a):
        return await self._conn.fetchrow(*a)

    async def fetchval(self, *a):
        return await self._conn.fetchval(*a)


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


async def _migrated(c: asyncpg.Connection) -> bool:
    return await c.fetchval("SELECT to_regprocedure('mydb.attr_value_key(text)') IS NOT NULL")


async def _apply_migration(c: asyncpg.Connection) -> None:
    if not await _migrated(c):
        await c.execute(_MIGRATION.read_text(encoding="utf-8"))
    if not await c.fetchval("SELECT to_regclass('mydb.attribute_value_mappings') IS NOT NULL"):
        await c.execute(_MIGRATION_183.read_text(encoding="utf-8"))
    # Запись значений идёт через имена (NEC-590): ключ имени и соответствия имён.
    if not await c.fetchval("SELECT to_regclass('mydb.uq_attributes_name_key') IS NOT NULL"):
        await c.execute((_ROOT / "migrations" / "197_attributes_name_key.sql").read_text(encoding="utf-8"))
    if not await c.fetchval("SELECT to_regclass('mydb.attribute_name_mappings') IS NOT NULL"):
        await c.execute((_ROOT / "migrations" / "198_attribute_name_mappings.sql").read_text(encoding="utf-8"))


async def _attribute(c: asyncpg.Connection) -> tuple[int, str]:
    name = f"it-586-{uuid.uuid4().hex[:8]}"
    aid = await c.fetchval(
        "INSERT INTO mydb.attributes (name, value_type) VALUES ($1, 'enum') RETURNING id", name
    )
    return aid, name


async def _value(c: asyncpg.Connection, aid: int, display: str) -> int:
    return await c.fetchval(
        "INSERT INTO mydb.attribute_values (attribute_id, display_value) VALUES ($1, $2) RETURNING id",
        aid, display,
    )


async def _link(c: asyncpg.Connection, product_id: int, value_id: int) -> None:
    await c.execute(
        "INSERT INTO mydb.product_attributes (product_id, attribute_value_id) VALUES ($1, $2)",
        product_id, value_id,
    )


async def _links(c: asyncpg.Connection, product_id: int, aid: int) -> list[int]:
    rows = await c.fetch(
        """
        SELECT pa.attribute_value_id FROM mydb.product_attributes pa
          JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
         WHERE pa.product_id = $1 AND av.attribute_id = $2
         ORDER BY 1
        """,
        product_id, aid,
    )
    return [r["attribute_value_id"] for r in rows]


# ── миграция ────────────────────────────────────────────────────────────────


async def test_migration_merges_case_and_space_variants(conn):
    if await _migrated(conn):
        pytest.skip("миграция 182 уже в локальной базе: засеять дубли не даст индекс")
    p1, p2, p3 = [r["id"] for r in await conn.fetch("SELECT id FROM mydb.products ORDER BY id LIMIT 3")]

    aid, _ = await _attribute(conn)
    big = await _value(conn, aid, "Дерево")
    small = await _value(conn, aid, "дерево")      # у него больше всего товаров
    loud = await _value(conn, aid, "  ДЕРЕВО ")
    other = await _value(conn, aid, "Металл")
    await _link(conn, p1, small)
    await _link(conn, p2, small)
    await _link(conn, p3, big)
    await _link(conn, p3, loud)                     # два варианта у одного товара
    await _link(conn, p1, other)

    tie_aid, _ = await _attribute(conn)
    older = await _value(conn, tie_aid, "Сталь")
    newer = await _value(conn, tie_aid, "сталь")
    spaced = await _value(conn, tie_aid, "  нержавеющая   сталь ")
    await _link(conn, p1, older)
    await _link(conn, p2, newer)

    await _apply_migration(conn)

    left = await conn.fetch(
        "SELECT id, display_value FROM mydb.attribute_values WHERE attribute_id = $1 ORDER BY id", aid
    )
    # Остаётся вариант большинства, в своём написании.
    assert [(r["id"], r["display_value"]) for r in left] == [(small, "дерево"), (other, "Металл")]
    assert await _links(conn, p1, aid) == sorted([small, other])
    assert await _links(conn, p2, aid) == [small]
    # У товара было два варианта — осталась одна связь.
    assert await _links(conn, p3, aid) == [small]

    # Поровну товаров — остаётся старший.
    tie_left = {r["id"]: r["display_value"] for r in await conn.fetch(
        "SELECT id, display_value FROM mydb.attribute_values WHERE attribute_id = $1", tie_aid
    )}
    assert tie_left == {older: "Сталь", spaced: "нержавеющая сталь"}
    assert await _links(conn, p2, tie_aid) == [older]
    assert newer not in tie_left

    # Склейка записана: куда ушло значение, как было написано, у каких товаров.
    merged = {r["loser_id"]: r for r in await conn.fetch(
        "SELECT * FROM mydb.attribute_value_merges WHERE loser_id = ANY($1::int[])",
        [big, loud, newer],
    )}
    assert merged[big]["keeper_id"] == small
    assert merged[big]["loser_display"] == "Дерево"
    assert merged[big]["product_ids"] == [p3]
    assert merged[loud]["loser_display"] == "  ДЕРЕВО "
    assert merged[newer]["keeper_id"] == older
    assert merged[newer]["product_ids"] == [p2]

    # Во всей базе не осталось двух значений с одним ключом.
    dups = await conn.fetchval(
        """
        SELECT count(*) FROM (
            SELECT 1 FROM mydb.attribute_values
             GROUP BY attribute_id, mydb.attr_value_key(display_value) HAVING count(*) > 1) d
        """
    )
    assert dups == 0

    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await _value(conn, aid, "ДЕРЕВО")


# ── пути записи после миграции ──────────────────────────────────────────────


async def test_cabinet_save_reuses_value_ignoring_case_and_spaces(conn):
    await _apply_migration(conn)
    aid, name = await _attribute(conn)
    existing = await _value(conn, aid, "Дерево")

    ids = await ProductRepository._resolve_attributes(conn, {name: "  ДЕРЕВО "})

    assert ids == [existing]
    count = await conn.fetchval("SELECT count(*) FROM mydb.attribute_values WHERE attribute_id = $1", aid)
    assert count == 1


async def test_yo_and_ye_are_one_value(conn):
    """«Чёрный» при заведённом «Черный» — то же значение; написание не трогается."""
    await _apply_migration(conn)
    aid, name = await _attribute(conn)
    existing = await _value(conn, aid, "Черный")

    assert await ProductRepository._resolve_attributes(conn, {name: "Чёрный"}) == [existing]
    with pytest.raises(asyncpg.UniqueViolationError):
        async with conn.transaction():
            await _value(conn, aid, "ЧЁРНЫЙ")
    assert await conn.fetchval("SELECT display_value FROM mydb.attribute_values WHERE id = $1", existing) == "Черный"


async def test_cabinet_save_stores_new_value_without_extra_spaces(conn):
    await _apply_migration(conn)
    aid, name = await _attribute(conn)

    [vid] = await ProductRepository._resolve_attributes(conn, {name: "  Мрамор   белый "})

    assert await conn.fetchval("SELECT display_value FROM mydb.attribute_values WHERE id = $1", vid) == "Мрамор белый"


async def test_import_batch_reuses_existing_and_folds_variants_within_batch(conn):
    await _apply_migration(conn)
    aid, name = await _attribute(conn)
    existing = await _value(conn, aid, "Дерево")

    result = await ProductRepository.resolve_attributes_bulk(
        conn,
        {(name, "дерево "), (name, "Дерево"), (name, "Новое"), (name, "новое"), (name, " НОВОЕ")},
    )

    assert result[(name, "дерево ")] == [existing]
    assert result[(name, "Дерево")] == [existing]
    # Три написания нового значения из одного файла — одна строка справочника.
    new_ids = {tuple(result[(name, v)]) for v in ("Новое", "новое", " НОВОЕ")}
    assert len(new_ids) == 1
    rows = await conn.fetch("SELECT display_value FROM mydb.attribute_values WHERE attribute_id = $1", aid)
    assert len(rows) == 2


async def test_admin_create_refuses_case_variant(conn):
    await _apply_migration(conn)
    aid, _ = await _attribute(conn)
    await _value(conn, aid, "Дерево")
    repo = AttributeRepository(_ConnAsPool(conn))

    with pytest.raises(AttributeValueExists):
        async with conn.transaction():
            await repo.create_value(AttributeValueCreate(attribute_id=aid, display_value=" дерево"))
