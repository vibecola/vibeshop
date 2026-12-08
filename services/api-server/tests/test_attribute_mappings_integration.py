"""Живая проверка NEC-591: соответствия значений характеристик.

Правила живут в базе (таблица соответствий, ключ mydb.attr_value_key) и в
SQL разрешителя, поэтому проверяются на настоящей базе, а не моком. Всё в
одной транзакции с откатом: миграции 182 и 183 применяются внутри неё, если
их ещё нет, и локальная база после прогона остаётся какой была.

Пароль читается из `secrets/` в корне монорепо напрямую, как в
`test_attribute_values_dedup_integration.py`.
"""

import uuid
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from app.config import settings
from app.database import init_db

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

_ROOT = Path(__file__).resolve().parents[1]
_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"
_MIGRATION_182 = _ROOT / "migrations" / "182_attribute_values_case_insensitive.sql"
_MIGRATION_183 = _ROOT / "migrations" / "183_attribute_value_mappings.sql"


def _secret(filename: str, fallback: str) -> str:
    path = _REPO_SECRETS / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return fallback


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


async def _apply(c: asyncpg.Connection) -> None:
    if not await c.fetchval("SELECT to_regprocedure('mydb.attr_value_key(text)') IS NOT NULL"):
        await c.execute(_MIGRATION_182.read_text(encoding="utf-8"))
    if not await c.fetchval("SELECT to_regclass('mydb.attribute_value_mappings') IS NOT NULL"):
        await c.execute(_MIGRATION_183.read_text(encoding="utf-8"))
    # Запись значений идёт через имена (NEC-590): ключ имени и соответствия имён.
    if not await c.fetchval("SELECT to_regclass('mydb.uq_attributes_name_key') IS NOT NULL"):
        await c.execute((_ROOT / "migrations" / "197_attributes_name_key.sql").read_text(encoding="utf-8"))
    if not await c.fetchval("SELECT to_regclass('mydb.attribute_name_mappings') IS NOT NULL"):
        await c.execute((_ROOT / "migrations" / "198_attribute_name_mappings.sql").read_text(encoding="utf-8"))


async def _attribute(c: asyncpg.Connection, value_type: str = "enum") -> tuple[int, str]:
    name = f"it-591-{uuid.uuid4().hex[:8]}"
    aid = await c.fetchval(
        "INSERT INTO mydb.attributes (name, value_type) VALUES ($1, $2) RETURNING id", name, value_type
    )
    return aid, name


async def _value(c: asyncpg.Connection, aid: int, display: str) -> int:
    return await c.fetchval(
        "INSERT INTO mydb.attribute_values (attribute_id, display_value) VALUES ($1, $2) RETURNING id",
        aid, display,
    )


async def _canon(c: asyncpg.Connection, aid: int, display: str) -> int:
    vid = await _value(c, aid, display)
    await c.execute("UPDATE mydb.attribute_values SET is_canonical = true WHERE id = $1", vid)
    return vid


async def _link(c: asyncpg.Connection, product_id: int, value_id: int, source: str = "import") -> None:
    await c.execute(
        "INSERT INTO mydb.product_attributes (product_id, attribute_value_id, source) VALUES ($1, $2, $3)",
        product_id, value_id, source,
    )


async def _map(c: asyncpg.Connection, aid: int, raw: str, action: str, ids: list[int]) -> None:
    await c.execute(
        "INSERT INTO mydb.attribute_value_mappings (attribute_id, raw_key, action, canonical_value_ids, decided_by)"
        " VALUES ($1, mydb.attr_value_key($2), $3, $4::int[], 'human')",
        aid, raw, action, ids,
    )


# ── Task 1: схема ───────────────────────────────────────────────────────────


async def test_schema(conn):
    await _apply(conn)
    default = await conn.fetchval(
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_schema='mydb' AND table_name='product_attributes' AND column_name='source'"
    )
    assert "'import'" in default
    with pytest.raises(asyncpg.CheckViolationError):
        async with conn.transaction():
            await conn.execute(
                "UPDATE mydb.product_attributes SET source='x' "
                "WHERE product_id=(SELECT min(product_id) FROM mydb.product_attributes)"
            )
    aid, _ = await _attribute(conn)
    with pytest.raises(asyncpg.CheckViolationError):
        async with conn.transaction():
            await _map(conn, aid, "пусто", "map", [])


# ── Task 2: разрешение значения при записи ─────────────────────────────────

from app.repositories.products import ProductRepository  # noqa: E402


async def _display(c: asyncpg.Connection, vid: int) -> str:
    return await c.fetchval("SELECT display_value FROM mydb.attribute_values WHERE id = $1", vid)


async def test_bulk_resolves_mapping_set_and_not_value(conn):
    await _apply(conn)
    aid, name = await _attribute(conn, "color")
    red = await _canon(conn, aid, "Красный")
    chrome = await _canon(conn, aid, "Хром")
    white = await _canon(conn, aid, "Белый")
    await _map(conn, aid, "краасный", "map", [red])
    await _map(conn, aid, "любой", "not_value", [])

    got = await ProductRepository.resolve_attributes_bulk(conn, {
        (name, "Краасный"), (name, "краасный "), (name, "Любой"),
        (name, "Хром;белый"), (name, "Хром/белый"), (name, "Новое"),
    })

    assert got[(name, "Краасный")] == [red]
    assert got[(name, "краасный ")] == [red]
    assert got[(name, "Любой")] == []
    assert got[(name, "Хром;белый")] == [chrome, white]
    assert got[(name, "Хром/белый")] == [chrome, white]
    [new_id] = got[(name, "Новое")]
    assert new_id not in (red, chrome, white)
    assert await _display(conn, new_id) == "Новое"


async def test_slash_is_not_a_separator_for_enum(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    await _canon(conn, aid, "Столовая")
    got = await ProductRepository.resolve_attributes_bulk(conn, {(name, "Столовая/кухня")})
    [vid] = got[(name, "Столовая/кухня")]
    assert await _display(conn, vid) == "Столовая/кухня"


async def test_set_with_unknown_part_stays_raw(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    await _canon(conn, aid, "Хром")
    got = await ProductRepository.resolve_attributes_bulk(conn, {(name, "Хром;непонятно")})
    [vid] = got[(name, "Хром;непонятно")]
    assert await _display(conn, vid) == "Хром;непонятно"


async def test_set_part_resolves_through_mapping(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    chrome = await _canon(conn, aid, "Хром")
    await _map(conn, aid, "краасный", "map", [red])
    got = await ProductRepository.resolve_attributes_bulk(conn, {(name, "хром; краасный; Хром")})
    assert got[(name, "хром; краасный; Хром")] == [chrome, red]


async def test_dead_canonical_id_falls_back_to_raw(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    await _map(conn, aid, "краасный", "map", [2_000_000_000])
    [vid] = (await ProductRepository.resolve_attributes_bulk(conn, {(name, "краасный")}))[(name, "краасный")]
    assert await _display(conn, vid) == "краасный"


async def test_skip_writes_raw(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    await _map(conn, aid, "3-4", "skip", [])
    [vid] = (await ProductRepository.resolve_attributes_bulk(conn, {(name, "3-4")}))[(name, "3-4")]
    assert await _display(conn, vid) == "3-4"


async def test_non_canonical_existing_value_is_reused_not_duplicated(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    raw = await _value(conn, aid, "Лофт")
    got = await ProductRepository.resolve_attributes_bulk(conn, {(name, "лофт")})
    assert got[(name, "лофт")] == [raw]


async def test_cabinet_resolve_uses_mappings_and_sets(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    white = await _canon(conn, aid, "Белый")
    await _map(conn, aid, "краасный", "map", [red])
    await _map(conn, aid, "любой", "not_value", [])
    other, other_name = await _attribute(conn)
    assert await ProductRepository._resolve_attributes(conn, {name: "Краасный"}) == [red]
    assert await ProductRepository._resolve_attributes(conn, {name: "красный;белый"}) == [red, white]
    assert await ProductRepository._resolve_attributes(conn, {name: "Любой", other_name: "Что-то"}) != []
    assert await ProductRepository._resolve_attributes(conn, {name: "Любой"}) == []


# ── Task 3: импорт и кабинет не стирают дописанное нейронкой ───────────────


async def _links_of(c: asyncpg.Connection, pid: int, aid: int) -> dict[int, str]:
    rows = await c.fetch(
        "SELECT pa.attribute_value_id, pa.source FROM mydb.product_attributes pa "
        "JOIN mydb.attribute_values v ON v.id = pa.attribute_value_id "
        "WHERE pa.product_id = $1 AND v.attribute_id = $2",
        pid, aid,
    )
    return {r["attribute_value_id"]: r["source"] for r in rows}


async def test_import_replace_keeps_enrichment_and_tolerates_overlap(conn):
    await _apply(conn)
    pid = await conn.fetchval("SELECT min(id) FROM mydb.products")
    aid, _ = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    power = await _value(conn, aid, "60")
    old = await _value(conn, aid, "Старое из фида")
    await _link(conn, pid, power, "enrichment")
    await _link(conn, pid, red, "enrichment")
    await _link(conn, pid, old, "import")

    await ProductRepository(None).replace_product_attributes_bulk(conn, [pid], [(pid, red, 0)])

    # Дописанное нейронкой осталось; своё старое импорт заменил; «Красный»,
    # пришедший и из фида, не упал на первичном ключе и не раздвоился — и
    # стал значением фида: фид его подтвердил.
    assert await _links_of(conn, pid, aid) == {power: "enrichment", red: "import"}


async def test_feed_confirming_enrichment_is_not_a_change_next_time(conn):
    """Иначе каждый прогон того же фида считал бы товар изменённым: событие в
    журнале, переиндексация, запись — навсегда."""
    await _apply(conn)
    pid = await conn.fetchval("SELECT min(id) FROM mydb.products")
    aid, _ = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    await _link(conn, pid, red, "enrichment")

    await ProductRepository(None).replace_product_attributes_bulk(conn, [pid], [(pid, red, 0)])

    state = await ProductRepository(None).fetch_import_state(conn, [pid])
    assert red in state[pid]["attribute_value_ids"]


async def test_import_state_ignores_enrichment(conn):
    await _apply(conn)
    pid = await conn.fetchval("SELECT min(id) FROM mydb.products")
    aid, _ = await _attribute(conn)
    v = await _value(conn, aid, "60")
    await _link(conn, pid, v, "enrichment")
    state = await ProductRepository(None).fetch_import_state(conn, [pid])
    assert v not in state[pid]["attribute_value_ids"]
    assert v not in state[pid]["attribute_pairs"].values()


async def test_single_import_upsert_keeps_enrichment(conn):
    from app.repositories.products import _replace_import_attributes

    await _apply(conn)
    pid = await conn.fetchval("SELECT min(id) FROM mydb.products")
    aid, _ = await _attribute(conn)
    power = await _value(conn, aid, "60")
    red = await _canon(conn, aid, "Красный")
    await _link(conn, pid, power, "enrichment")
    await _replace_import_attributes(conn, [pid], [(pid, red, 0)])
    assert await _links_of(conn, pid, aid) == {power: "enrichment", red: "import"}


async def test_cabinet_save_keeps_source_of_values_left_in_form(conn):
    from app.repositories.products import _replace_own_attributes

    await _apply(conn)
    pid = await conn.fetchval("SELECT min(id) FROM mydb.products")
    aid, _ = await _attribute(conn)
    power = await _value(conn, aid, "60")
    gone = await _value(conn, aid, "Убрали в форме")
    red = await _canon(conn, aid, "Красный")
    await _link(conn, pid, power, "enrichment")
    await _link(conn, pid, gone, "enrichment")

    # Человек сохранил карточку: мощность оставил, лишнее убрал, цвет добавил.
    await _replace_own_attributes(conn, pid, [power, red])

    assert await _links_of(conn, pid, aid) == {power: "enrichment", red: "import"}


# ── Task 4: решение и применение задним числом ─────────────────────────────


def _repo():
    from app.repositories.attribute_mappings import AttributeMappingRepository

    return AttributeMappingRepository


async def _two_products(c: asyncpg.Connection) -> tuple[int, int]:
    p1, p2 = [r["id"] for r in await c.fetch("SELECT id FROM mydb.products ORDER BY id LIMIT 2")]
    return p1, p2


async def test_map_retro_applies_and_dedupes(conn):
    await _apply(conn)
    p1, p2 = await _two_products(conn)
    aid, name = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    raw = await _value(conn, aid, "краасный")
    await _link(conn, p1, raw)
    await _link(conn, p2, raw, "enrichment")
    await _link(conn, p2, red)

    touched = await _repo().decide(conn, raw, "map", [red], "ai")

    assert sorted(p for _, p in touched) == sorted([p1, p2])
    assert await _links_of(conn, p1, aid) == {red: "import"}
    # У p2 канон уже был — связь одна, источник не перезаписан.
    assert await _links_of(conn, p2, aid) == {red: "import"}
    assert await conn.fetchval("SELECT count(*) FROM mydb.attribute_values WHERE id = $1", raw) == 0
    m = await conn.fetchrow("SELECT * FROM mydb.attribute_value_mappings WHERE attribute_id = $1", aid)
    assert (m["raw_key"], m["action"], m["decided_by"]) == ("краасный", "map", "ai")
    assert sorted(m["product_ids"]) == sorted([p1, p2])
    # Следующая запись того же написания — уже канон.
    got = await ProductRepository.resolve_attributes_bulk(conn, {(name, "Краасный")})
    assert got[(name, "Краасный")] == [red]


async def test_map_keeps_enrichment_source(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, _ = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    raw = await _value(conn, aid, "краасный")
    await _link(conn, pid, raw, "enrichment")
    await _repo().decide(conn, raw, "map", [red], "ai")
    assert await _links_of(conn, pid, aid) == {red: "enrichment"}


async def test_map_to_other_attribute(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    color, _ = await _attribute(conn, "color")
    tint, _ = await _attribute(conn)
    yes = await _canon(conn, tint, "Да")
    raw = await _value(conn, color, "Колеруется в любой цвет")
    await _link(conn, pid, raw)
    await _repo().decide(conn, raw, "map", [yes], "human")
    assert await _links_of(conn, pid, tint) == {yes: "import"}
    assert await _links_of(conn, pid, color) == {}


async def test_map_to_set_of_values(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, _ = await _attribute(conn, "color")
    chrome = await _canon(conn, aid, "Хром")
    white = await _canon(conn, aid, "Белый")
    raw = await _value(conn, aid, "Хромированный белый")
    await _link(conn, pid, raw)
    await _repo().decide(conn, raw, "map", [chrome, white], "human")
    assert await _links_of(conn, pid, aid) == {chrome: "import", white: "import"}


async def test_not_value_drops_links(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, name = await _attribute(conn)
    raw = await _value(conn, aid, "Любой")
    await _link(conn, pid, raw)
    touched = await _repo().decide(conn, raw, "not_value", [], "human")
    assert [p for _, p in touched] == [pid]
    assert await _links_of(conn, pid, aid) == {}
    assert (await ProductRepository.resolve_attributes_bulk(conn, {(name, "любой")}))[(name, "любой")] == []


async def test_decide_rejects_non_canonical_target(conn):
    await _apply(conn)
    aid, _ = await _attribute(conn)
    raw = await _value(conn, aid, "краасный")
    other = await _value(conn, aid, "тоже сырое")
    with pytest.raises(ValueError, match="Значение не из канона"):
        async with conn.transaction():
            await _repo().decide(conn, raw, "map", [other], "ai")
    with pytest.raises(ValueError, match="Значение не из канона"):
        async with conn.transaction():
            await _repo().decide(conn, raw, "map", [2_000_000_000], "ai")
    with pytest.raises(ValueError, match="Укажите"):
        async with conn.transaction():
            await _repo().decide(conn, raw, "map", [], "ai")
    assert await conn.fetchval("SELECT count(*) FROM mydb.attribute_value_mappings WHERE attribute_id = $1", aid) == 0


async def test_decide_refuses_mapping_value_to_itself(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, _ = await _attribute(conn)
    raw = await _value(conn, aid, "краасный")
    await _link(conn, pid, raw)
    with pytest.raises(ValueError, match="к самому себе"):
        async with conn.transaction():
            await _repo().decide(conn, raw, "map", [raw], "human")
    assert await _links_of(conn, pid, aid) == {raw: "import"}


async def test_decide_unknown_value(conn):
    await _apply(conn)
    with pytest.raises(LookupError):
        await _repo().decide(conn, 2_000_000_000, "skip", [], "ai")


async def test_skip_records_and_changes_nothing(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, _ = await _attribute(conn)
    raw = await _value(conn, aid, "3-4")
    await _link(conn, pid, raw)
    assert await _repo().decide(conn, raw, "skip", [], "ai") == []
    assert await _links_of(conn, pid, aid) == {raw: "import"}
    assert await conn.fetchval(
        "SELECT action FROM mydb.attribute_value_mappings WHERE attribute_id = $1", aid
    ) == "skip"


async def test_redeciding_replaces_the_mapping(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, name = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    raw = await _value(conn, aid, "бордо")
    await _link(conn, pid, raw)
    await _repo().decide(conn, raw, "skip", [], "ai")
    await _repo().decide(conn, raw, "map", [red], "human")
    m = await conn.fetchrow("SELECT action, decided_by FROM mydb.attribute_value_mappings WHERE attribute_id = $1", aid)
    assert (m["action"], m["decided_by"]) == ("map", "human")
    assert await _links_of(conn, pid, aid) == {red: "import"}


# ── Task 5: очередь и список соответствий ──────────────────────────────────


async def _important(c: asyncpg.Connection, aid: int) -> None:
    cid = await c.fetchval("SELECT min(id) FROM mydb.categories")
    await c.execute(
        "INSERT INTO mydb.category_attributes (category_id, attribute_id, is_required) VALUES ($1, $2, true)",
        cid, aid,
    )


async def test_queue_holds_only_unresolved_values_of_important_attributes(conn):
    await _apply(conn)
    p1, p2 = await _two_products(conn)
    aid, name = await _attribute(conn)
    await _important(conn, aid)
    red = await _canon(conn, aid, "Красный")
    raw = await _value(conn, aid, "краасный")
    idle = await _value(conn, aid, "без товаров")
    doubt = await _value(conn, aid, "3-4")
    await _link(conn, p1, red)
    await _link(conn, p1, raw)
    await _link(conn, p2, raw)
    await _link(conn, p2, doubt)
    await _repo().decide(conn, doubt, "skip", [], "ai")
    outside, _ = await _attribute(conn)          # не в наборах — не важная
    await _link(conn, p1, await _value(conn, outside, "мусор"))

    for_ai = await _repo().queue(conn, include_skipped=False, attribute_id=aid, limit=50, offset=0)
    for_human = await _repo().queue(conn, include_skipped=True, attribute_id=aid, limit=50, offset=0)
    everything = await _repo().queue(conn, include_skipped=True, attribute_id=None, limit=5000, offset=0)

    assert [(q["value_id"], q["product_count"]) for q in for_ai] == [(raw, 2)]
    item = for_ai[0]
    assert item["attribute"] == {"id": aid, "name": name, "kind": "enum", "unit": None, "is_multi": True}
    assert item["canon"] == [{"id": red, "display_value": "Красный"}]
    assert sorted(e["product_id"] for e in item["examples"]) == sorted([p1, p2])
    assert {q["value_id"]: q["skipped"] for q in for_human} == {raw: False, doubt: True}
    assert idle not in {q["value_id"] for q in everything}
    assert outside not in {q["attribute"]["id"] for q in everything}


async def test_mappings_list_shows_aliases_including_ones_from_other_attributes(conn):
    await _apply(conn)
    pid, _ = await _two_products(conn)
    tint, _ = await _attribute(conn)
    yes = await _canon(conn, tint, "Да")
    color, _ = await _attribute(conn, "color")
    raw = await _value(conn, color, "Колеруется в любой цвет")
    await _link(conn, pid, raw)
    await _repo().decide(conn, raw, "map", [yes], "ai")
    own = await _value(conn, tint, "есть")
    await _link(conn, pid, own)
    await _repo().decide(conn, own, "map", [yes], "human")

    rows = await _repo().mappings_for(conn, tint)

    assert sorted((r["raw_key"], r["decided_by"], r["product_count"]) for r in rows) == [
        ("есть", "human", 1),
        ("колеруется в любой цвет", "ai", 1),
    ]
    assert all(r["canonical_value_ids"] == [yes] for r in rows)


async def test_decide_refuses_canonical_value(conn):
    """Канон не сводят и не объявляют «не значением»: иначе одно нажатие удаляет
    «Красный» у тысяч товаров и хоронит все соответствия, что на него указывали."""
    await _apply(conn)
    pid, _ = await _two_products(conn)
    aid, _ = await _attribute(conn)
    red = await _canon(conn, aid, "Красный")
    bordo = await _canon(conn, aid, "Бордовый")
    await _link(conn, pid, red)
    for action, ids in (("not_value", []), ("map", [bordo]), ("skip", [])):
        with pytest.raises(ValueError, match="уже в каноне"):
            async with conn.transaction():
                await _repo().decide(conn, red, action, ids, "ai")
    assert await _links_of(conn, pid, aid) == {red: "import"}


async def test_cabinet_resolve_accepts_several_values_of_one_attribute(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    chrome = await _canon(conn, aid, "Хром")
    white = await _canon(conn, aid, "Белый")
    assert await ProductRepository._resolve_attributes(conn, {name: ["Хром", "белый", "хром"]}) == [chrome, white]


# ── ревью: решение не пересекается с идущей записью значений ───────────────


@pytest_asyncio.fixture
async def conn2():
    """Второе соединение в своей транзакции с откатом — «другой процесс»."""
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


async def _holds_advisory(c: asyncpg.Connection, mode: str) -> bool:
    from app.repositories.attribute_mappings import VALUE_WRITES_LOCK

    return await c.fetchval(
        "SELECT count(*) > 0 FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
        " AND mode = $1 AND ((classid::bigint << 32) | objid::bigint) = $2",
        mode, VALUE_WRITES_LOCK,
    )


async def test_value_writes_share_the_lock_and_decide_waits_for_them(conn, conn2):
    """Импорт разрешил «краасный» в сырой id и ещё не записал связь, а решение
    уже удалило эту строку — вставка связи падает на внешнем ключе, и пакет
    целиком помечается ошибкой (или два процесса упираются друг в друга).
    Запись значений держит замок разделяемо до конца транзакции — друг другу
    импорты не мешают, — а решение берёт его исключительно и ждёт."""
    from app.repositories.attribute_mappings import lock_for_decision, lock_for_value_writes

    await lock_for_value_writes(conn)
    await lock_for_value_writes(conn2)          # два импорта одновременно — можно
    await conn2.execute("SET LOCAL lock_timeout = '300ms'")
    with pytest.raises(asyncpg.LockNotAvailableError):
        await lock_for_decision(conn2)          # решение ждёт идущую запись


async def test_writes_and_decide_take_the_lock(conn):
    await _apply(conn)
    aid, name = await _attribute(conn)
    await ProductRepository.resolve_attributes_bulk(conn, {(name, "краасный")})
    assert await _holds_advisory(conn, "ShareLock")

    raw = await _value(conn, aid, "Любой")
    await _repo().decide(conn, raw, "not_value", [], "ai")
    assert await _holds_advisory(conn, "ExclusiveLock")
