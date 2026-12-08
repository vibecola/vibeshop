"""Отклонение предложения с созданием новой категории на его месте.

Ручка «Создать вместо предложенной» почти всегда вызывается, чтобы оставить
имя предложения и поменять только место в дереве. Пока новая категория
вставлялась до удаления отклонённой, это было невозможно: предложение ещё
держало своё имя, и `unique_category_name` отвечал отказом. Админ обходил это
строчной буквой, и в каталоге оседали «лепной декор» и «клей».

Поэтому соединение здесь не немой мок, а крошечная модель того единственного
правила базы, из-за которого всё ломалось: два ряда с одинаковым `name` не
уживаются. Тест проходит только при правильном порядке внутри транзакции.
"""
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import pytest

from app.exceptions import CategoryExists
from app.repositories.categories import CategoryRepository


class FakeConn:
    """Соединение с одним правилом: имя категории уникально.

    Хранит имена живых категорий и привязку групп товаров к категориям, потому
    что тесты ниже спрашивают именно их: освободилось ли имя к моменту вставки
    и куда в итоге приехали товары.
    """

    NEW_ID = 900

    def __init__(self, names: dict[int, str], groups: dict[int, int | None]):
        self.names = dict(names)
        self.groups = dict(groups)
        self.audit: list[tuple] = []
        self.statements: list[str] = []

    # --- контекст-менеджеры asyncpg ---

    def transaction(self):
        tx = MagicMock()
        tx.__aenter__ = AsyncMock(return_value=None)
        tx.__aexit__ = AsyncMock(return_value=False)
        return tx

    # --- запросы ---

    async def fetchrow(self, sql: str, *args):
        self.statements.append(sql)
        if "INSERT INTO mydb.categories" in sql:
            name = args[0]
            if name in self.names.values():
                raise asyncpg.UniqueViolationError(
                    'duplicate key value violates unique constraint "unique_category_name"'
                )
            self.names[self.NEW_ID] = name
            return {
                "id": self.NEW_ID,
                "name": name,
                "slug": args[1],
                "parent_id": args[2] if len(args) > 2 else None,
                "sort_order": 0,
                "icon": None,
                "image_url": "",
                "thumbnail_url": None,
                "is_verified": True,
                "suggested_by_company_id": None,
            }
        if "FROM mydb.categories" in sql:
            cat_id = args[0]
            if cat_id not in self.names:
                return None
            return {"id": cat_id, "name": self.names[cat_id]}
        return None

    async def fetch(self, sql: str, *args):
        self.statements.append(sql)
        if "FROM mydb.productgroup" in sql:
            return [{"id": gid} for gid, cid in self.groups.items() if cid == args[0]]
        return []

    async def fetchval(self, sql: str, *args):
        self.statements.append(sql)
        # generate_unique_slug: свободный slug
        if "slug" in sql:
            return None
        if "FROM mydb.categories" in sql:
            cat_id = args[0]
            return cat_id if cat_id in self.names else None
        return None

    async def execute(self, sql: str, *args):
        self.statements.append(sql)
        if "category_audit_log" in sql:
            self.audit.append(args)
            return "INSERT 0 1"
        if "DELETE FROM mydb.categories" in sql:
            self.names.pop(args[0], None)
            return "DELETE 1"
        if "UPDATE mydb.productgroup" in sql and "= NULL" in sql:
            for gid, cid in list(self.groups.items()):
                if cid == args[0]:
                    self.groups[gid] = None
            return "UPDATE 1"
        if "UPDATE mydb.productgroup" in sql:
            target, ids = args[0], args[1]
            for gid in ids:
                self.groups[gid] = target
            return "UPDATE 1"
        return "OK"


def _repo(conn: FakeConn) -> CategoryRepository:
    pool = MagicMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=conn)
    cm.__aexit__ = AsyncMock(return_value=False)
    pool.acquire = MagicMock(return_value=cm)
    return CategoryRepository(pool)


@pytest.mark.asyncio
async def test_new_category_may_reuse_the_rejected_name():
    """Имя отклонённого предложения освобождается до вставки новой категории."""
    conn = FakeConn(names={42: "Постеры"}, groups={1: 42, 2: 42})

    result = await _repo(conn).reject_and_create(
        rejected_id=42,
        name="Постеры",
        parent_id=None,
        sort_order=0,
        admin_user_id=6,
        actor="admin:6",
    )

    assert result["new_category"]["name"] == "Постеры"
    assert 42 not in conn.names


@pytest.mark.asyncio
async def test_products_end_up_in_the_new_category():
    """Товары отклонённой категории переезжают в созданную, а не теряются."""
    conn = FakeConn(names={42: "Постеры"}, groups={1: 42, 2: 42, 3: 7})

    result = await _repo(conn).reject_and_create(
        rejected_id=42,
        name="Постеры",
        parent_id=None,
        sort_order=0,
        admin_user_id=6,
        actor="admin:6",
    )

    new_id = result["new_category"]["id"]
    assert conn.groups == {1: new_id, 2: new_id, 3: 7}
    assert sorted(result["product_group_ids"]) == [1, 2]


@pytest.mark.asyncio
async def test_deletion_of_the_suggestion_reaches_the_audit_log():
    """Удаление предложения перестаёт быть невидимым: в аудите есть и delete, и create."""
    conn = FakeConn(names={42: "Постеры"}, groups={})

    await _repo(conn).reject_and_create(
        rejected_id=42,
        name="Постеры",
        parent_id=None,
        sort_order=0,
        admin_user_id=6,
        actor="admin:6",
    )

    actions = [args[0] for args in conn.audit]
    assert "delete" in actions
    assert "create" in actions
    assert all("admin:6" in args for args in conn.audit)


@pytest.mark.asyncio
async def test_name_taken_by_someone_else_still_fails():
    """Чужое имя по-прежнему отказ: освобождается только имя отклонённого."""
    conn = FakeConn(names={42: "Постеры", 99: "Плакаты"}, groups={})

    with pytest.raises(CategoryExists) as caught:
        await _repo(conn).reject_and_create(
            rejected_id=42,
            name="Плакаты",
            parent_id=None,
            sort_order=0,
            admin_user_id=6,
            actor="admin:6",
        )

    assert "Плакаты" in str(caught.value)
