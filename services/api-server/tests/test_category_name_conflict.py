"""Отказы по имени категории и по удалению обязаны называть причину.

До этого файла сервер отвечал «Имя 'Клей' уже используется» и «в ней есть
товары». Оба отказа верны и оба бесполезны: они не говорят, ЧТО именно держит
имя и СКОЛЬКО товаров мешает. Держателем при этом бывает строка, которой в
дереве не видно: ожидающее предложение чужой компании. Именно так админ и
приходил к обходу строчной буквой, а в каталоге оседали «клей», «наклейки» и
«лепной декор».

Соединение здесь не немой мок, а маленькая модель таблицы категорий уже ПОСЛЕ
миграции 167: имя уникально без учёта регистра и надгробия объединения его не
держат. Тест на моке, который вёл бы себя как старая база, проверял бы прошлое.

Живую проверку самих правил базы делает `test_category_integrity_integration.py`.
Здесь проверяются слова, которыми сервер объясняет отказ.
"""

from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from app.exceptions import CategoryExists, CategoryHasProducts
from app.models import CategoryCreate, CategoryUpdate
from app.repositories.categories import CategoryRepository

TRIGGER_TEXT = (
    'Нельзя удалить категорию "Постеры" (id=425) — в ней есть товары. '
    "Сначала переместите или удалите все товары."
)


class FakeConn:
    """Категории с правилами базы после миграции 167.

    Знает ровно то, что нужно этим тестам: имя занято без учёта регистра, но
    только видимой строкой; удаление отбивает триггер; живые товары можно
    посчитать.
    """

    NEW_ID = 900

    def __init__(self, rows: dict[int, dict], *, live_products: dict[int, int] | None = None):
        self.rows = {rid: dict(row) for rid, row in rows.items()}
        self.live_products = dict(live_products or {})
        self.audit: list[tuple] = []

    # --- контекст-менеджеры asyncpg ---

    def transaction(self):
        tx = MagicMock()
        tx.__aenter__ = AsyncMock(return_value=None)
        tx.__aexit__ = AsyncMock(return_value=False)
        return tx

    # --- вспомогательное ---

    def _holder(self, name: str, exclude_id: int | None):
        for rid, row in self.rows.items():
            if rid == exclude_id:
                continue
            if row["name"].lower() == name.lower():
                return rid, row
        return None, None

    # --- запросы ---

    async def fetchrow(self, sql: str, *args):
        if "LEFT JOIN mydb.companies" in sql:
            rid, row = self._holder(args[0], args[1] if len(args) > 1 else None)
            if rid is None:
                return None
            return {
                "id": rid,
                "name": row["name"],
                "is_verified": row.get("is_verified", True),
                "suggested_by_company_id": row.get("suggested_by_company_id"),
                "company_name": row.get("company_name"),
            }

        if "INSERT INTO mydb.categories" in sql:
            name = args[0]
            rid, _ = self._holder(name, None)
            if rid is not None:
                raise asyncpg.UniqueViolationError(
                    'duplicate key value violates unique index "uq_categories_name_lower"'
                )
            self.rows[self.NEW_ID] = {"name": name, "is_verified": True}
            return self._as_category(self.NEW_ID)

        if "UPDATE mydb.categories" in sql:
            # repo.update: $1 name, $6 id
            new_name, category_id = args[0], args[5]
            if category_id not in self.rows:
                return None
            if new_name is not None:
                rid, _ = self._holder(new_name, category_id)
                if rid is not None:
                    raise asyncpg.UniqueViolationError(
                        'duplicate key value violates unique index "uq_categories_name_lower"'
                    )
                self.rows[category_id]["name"] = new_name
            return self._as_category(category_id)

        if "FROM mydb.categories" in sql:
            rid = args[0]
            if rid not in self.rows:
                return None
            return {"id": rid, "name": self.rows[rid]["name"]}

        return None

    def _as_category(self, rid: int) -> dict:
        row = self.rows[rid]
        return {
            "id": rid,
            "name": row["name"],
            "slug": f"slug-{rid}",
            "parent_id": row.get("parent_id"),
            "sort_order": 0,
            "icon": None,
            "image_url": "",
            "thumbnail_url": None,
            "is_verified": row.get("is_verified", True),
            "suggested_by_company_id": row.get("suggested_by_company_id"),
        }

    async def fetch(self, sql: str, *args):
        return []

    async def fetchval(self, sql: str, *args):
        if "ORDER BY LENGTH" in sql:  # generate_unique_slug
            return None
        if "count(*)" in sql and "p.deleted_at IS NULL" in sql:
            return self.live_products.get(args[0], 0)
        if "SELECT name FROM mydb.categories" in sql:
            row = self.rows.get(args[0])
            return row["name"] if row else None
        if "FROM mydb.categories" in sql:
            return args[0] if args[0] in self.rows else None
        return None

    async def execute(self, sql: str, *args):
        if "category_audit_log" in sql:
            self.audit.append(args)
            return "INSERT 0 1"
        if "DELETE FROM mydb.categories" in sql:
            category_id = args[0]
            if self.live_products.get(category_id):
                raise asyncpg.exceptions.RaiseError(TRIGGER_TEXT)
            self.rows.pop(category_id, None)
            return "DELETE 1"
        return "OK"


class FakePool:
    """Пул, отдающий одно и то же соединение и напрямую, и через acquire()."""

    def __init__(self, conn: FakeConn):
        self.conn = conn

    def acquire(self):
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=self.conn)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    async def fetchrow(self, sql, *args):
        return await self.conn.fetchrow(sql, *args)

    async def fetchval(self, sql, *args):
        return await self.conn.fetchval(sql, *args)

    async def fetch(self, sql, *args):
        return await self.conn.fetch(sql, *args)

    async def execute(self, sql, *args):
        return await self.conn.execute(sql, *args)


def _repo(conn: FakeConn) -> CategoryRepository:
    return CategoryRepository(FakePool(conn))


# ──────────────────────────────────────────────────────────────
# Кто держит имя
# ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_create_names_the_category_holding_the_name():
    """Отказ называет категорию и её id, а не только само имя."""
    conn = FakeConn({42: {"name": "Клей", "is_verified": True}})

    with pytest.raises(CategoryExists) as caught:
        await _repo(conn).create(CategoryCreate(name="Клей"))

    message = str(caught.value)
    assert "категорией" in message
    assert "«Клей»" in message
    assert "42" in message


@pytest.mark.asyncio
async def test_create_names_the_pending_suggestion_and_its_company():
    """Предложения в дереве не видно, поэтому отказ обязан сказать, где искать."""
    conn = FakeConn(
        {
            418: {
                "name": "Клей",
                "is_verified": False,
                "suggested_by_company_id": 22,
                "company_name": "Ромашка",
            }
        }
    )

    with pytest.raises(CategoryExists) as caught:
        await _repo(conn).create(CategoryCreate(name="Клей"))

    message = str(caught.value)
    assert "предложением" in message
    assert "Ромашка" in message
    assert "Предложенные" in message


@pytest.mark.asyncio
async def test_case_difference_is_reported_as_a_conflict():
    """«клей» при живом «Клей» — отказ, и в нём видно чужое написание."""
    conn = FakeConn({42: {"name": "Клей", "is_verified": True}})

    with pytest.raises(CategoryExists) as caught:
        await _repo(conn).create(CategoryCreate(name="клей"))

    message = str(caught.value)
    assert "«Клей»" in message
    assert "регистр" in message.lower()


@pytest.mark.asyncio
async def test_rename_reports_the_holder():
    """Переименование в занятое имя объясняется так же, как создание."""
    conn = FakeConn(
        {
            42: {"name": "Клей", "is_verified": True},
            43: {"name": "Плитка", "is_verified": True},
        }
    )

    with pytest.raises(CategoryExists) as caught:
        await _repo(conn).update(43, CategoryUpdate(name="Клей"), {"name"})

    assert "«Клей»" in str(caught.value)
    assert "42" in str(caught.value)


@pytest.mark.asyncio
async def test_category_may_keep_its_own_name():
    """Сохранение без переименования не конфликт сама с собой."""
    conn = FakeConn({42: {"name": "Клей", "is_verified": True}})

    updated = await _repo(conn).update(42, CategoryUpdate(name="Клей"), {"name"})

    assert updated["name"] == "Клей"


@pytest.mark.asyncio
async def test_suggestion_from_company_reports_the_holder():
    """Компания получает то же объяснение, что и админ."""
    conn = FakeConn({42: {"name": "Клей", "is_verified": True}})

    with pytest.raises(CategoryExists) as caught:
        await _repo(conn).suggest_categories([{"name": "Клей"}], company_id=22)

    assert "«Клей»" in str(caught.value)
    assert "42" in str(caught.value)


# ──────────────────────────────────────────────────────────────
# Сколько товаров держит категорию
# ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_delete_says_how_many_live_products_block_it():
    """Отказ в удалении называет число живых товаров.

    Счётчик в дереве считает только опубликованные, поэтому «0 тов.» на экране
    и отказ сервера расходятся. Число в отказе снимает этот разрыв.
    """
    conn = FakeConn({425: {"name": "Постеры", "is_verified": True}}, live_products={425: 3})

    with pytest.raises(CategoryHasProducts) as caught:
        await _repo(conn).delete(425)

    message = str(caught.value)
    assert "3" in message
    assert "Постеры" in message


@pytest.mark.asyncio
async def test_delete_passes_through_the_trigger_text_when_the_child_blocks():
    """У самой категории товаров нет, мешает потомок — триггер назвал его сам.

    Придумывать своё число здесь нельзя: у этой категории оно ноль, а удаление
    всё равно не проходит.
    """
    conn = FakeConn(
        {
            10: {"name": "Освещение", "is_verified": True},
            11: {"name": "Постеры", "is_verified": True, "parent_id": 10},
        },
        live_products={10: 0},
    )
    conn.live_products[10] = 0

    async def blocked_execute(sql, *args):
        if "DELETE FROM mydb.categories" in sql:
            raise asyncpg.exceptions.RaiseError(TRIGGER_TEXT)
        return "OK"

    conn.execute = blocked_execute

    with pytest.raises(CategoryHasProducts) as caught:
        await _repo(conn).delete(10)

    assert "Постеры" in str(caught.value)


@pytest.mark.asyncio
async def test_delete_without_products_succeeds():
    """Сторож: пустая категория удаляется и попадает в аудит."""
    conn = FakeConn({425: {"name": "Постеры", "is_verified": True}})

    await _repo(conn).delete(425, actor="admin:6")

    assert 425 not in conn.rows
    assert any("delete" in args for args in conn.audit)
