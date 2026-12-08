"""Живая проверка двух правил целостности категорий: удаление и занятое имя.

Оба правила живут в базе — в триггере и в уникальном индексе, — а не в Python.
Проверять их моком значило бы проверять мок, поэтому файл идёт под маркером
`integration` и требует настоящую БД.

**Правило 1. Категорию держат только живые товары.**
`prevent_hard_delete_category` считала любую строку `products`, включая мягко
удалённые. Экран при этом показывал «В этой категории пока пусто», потому что
счётчик дерева смотрит на `deleted_at IS NULL`. Получалась категория, которой
по экрану нет, а удалить нельзя: «Постеры» (id=425) на проде, «Радиаторы
алюминиевые боковое подключение» (id=309) в деве.

**Правило 2. Имя уникально без учёта регистра.**
`unique_category_name` был `UNIQUE (name)`, с учётом регистра, и регистр давал
обход: «Клей» занято — заводим «клей». Так в каталоге появились «клей»,
«наклейки» и «лепной декор» со строчной буквы. Надгробия объединения, которые
держали имя невидимой строкой, миграции 168 и 169 убрали из схемы вовсе.

Пароль читается из `secrets/` в корне монорепо напрямую, а не через
`app.config._SECRETS_DIR`: conftest подменяет тот путь на несуществующий
каталог, и тест, полагающийся на него, молча уходит в skip вместо проверки.
"""

import uuid
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from app.config import settings
from app.database import init_db
from app.repositories.categories import CategoryRepository

# integration: нужна живая БД. Фикстура пропускает себя сама, но гейт в CI
# отбирает маркером — пропуск это свойство окружения, а состав гейта должен
# быть свойством теста.
pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

# services/api-server/tests → BuildShop/secrets
_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"


def _secret(filename: str, fallback: str) -> str:
    path = _REPO_SECRETS / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return fallback


async def _connect_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=_secret("db_user.txt", settings.DB_USER),
        password=_secret("db_password.txt", settings.DB_PASSWORD),
        database=_secret("db_name.txt", settings.DB_NAME),
        min_size=1,
        max_size=3,
        init=init_db,
    )


class _Catalog:
    """Категории и товары, созданные тестом, и уборка за собой.

    Уборка идёт снизу вверх: товары, потом группы, потом категории. Обратный
    порядок упёрся бы в собственные триггеры целостности — ровно в те, которые
    этот файл и проверяет.
    """

    def __init__(self, pool: asyncpg.Pool, company_id: int):
        self.pool = pool
        self.company_id = company_id
        self.category_ids: list[int] = []
        self.group_ids: list[int] = []
        self.product_ids: list[int] = []

    async def category(self, name: str, parent_id: int | None = None) -> int:
        category_id = await self.pool.fetchval(
            """
            INSERT INTO mydb.categories (name, slug, parent_id, sort_order, image_url, is_verified)
            VALUES ($1, $2, $3, 0, '', TRUE)
            RETURNING id
            """,
            name,
            f"it-{uuid.uuid4()}",
            parent_id,
        )
        self.category_ids.append(category_id)
        return category_id

    async def product(
        self, category_id: int, *, soft_deleted: bool, published: bool = True
    ) -> int:
        group_id = await self.pool.fetchval(
            "INSERT INTO mydb.productgroup (category_id, company_id) VALUES ($1, $2) RETURNING id",
            category_id,
            self.company_id,
        )
        self.group_ids.append(group_id)
        product_id = await self.pool.fetchval(
            """
            INSERT INTO mydb.products (group_id, name, company_id, deleted_at, is_published)
            VALUES ($1, $2, $3, $4, $5)
            RETURNING id
            """,
            group_id,
            f"тестовый товар {uuid.uuid4()}",
            self.company_id,
            datetime.now(UTC) if soft_deleted else None,
            published,
        )
        self.product_ids.append(product_id)
        return product_id

    async def cleanup(self) -> None:
        if self.product_ids:
            await self.pool.execute(
                "DELETE FROM mydb.products WHERE id = ANY($1::int[])", self.product_ids
            )
        if self.group_ids:
            await self.pool.execute(
                "DELETE FROM mydb.productgroup WHERE id = ANY($1::int[])", self.group_ids
            )
        if self.category_ids:
            await self.pool.execute(
                "DELETE FROM mydb.categories WHERE id = ANY($1::int[])", self.category_ids
            )


@pytest_asyncio.fixture
async def catalog():
    try:
        pool = await _connect_pool()
    except Exception as exc:  # pragma: no cover - окружение без БД
        pytest.skip(f"DB unavailable: {exc}")

    company_id = await pool.fetchval("SELECT id FROM mydb.companies ORDER BY id LIMIT 1")
    if company_id is None:
        await pool.close()
        pytest.skip("В базе нет ни одной компании — товар не к чему привязать")

    helper = _Catalog(pool, company_id)
    try:
        yield helper
    finally:
        await helper.cleanup()
        await pool.close()


def _name() -> str:
    return f"Тест целостности {uuid.uuid4()}"


# ──────────────────────────────────────────────────────────────
# Правило 1: удаление держат только живые товары
# ──────────────────────────────────────────────────────────────


async def test_soft_deleted_products_do_not_block_delete(catalog):
    """Категория, где все товары мягко удалены, удаляется.

    Это тот самый случай, который экран показывает как пустой: счётчик дерева
    считает `deleted_at IS NULL`, а триггер считал все строки подряд.
    """
    category_id = await catalog.category(_name())
    await catalog.product(category_id, soft_deleted=True)
    await catalog.product(category_id, soft_deleted=True)

    await catalog.pool.execute("DELETE FROM mydb.categories WHERE id = $1", category_id)

    remaining = await catalog.pool.fetchval(
        "SELECT count(*) FROM mydb.categories WHERE id = $1", category_id
    )
    assert remaining == 0


async def test_live_product_blocks_delete(catalog):
    """Живой товар по-прежнему отбивает удаление.

    Сторож против того, чтобы правило 1 сняли целиком: убрать триггер — и
    категория утащит товары в никуда через FK ON DELETE SET NULL.
    """
    category_id = await catalog.category(_name())
    await catalog.product(category_id, soft_deleted=False)

    with pytest.raises(asyncpg.exceptions.RaiseError, match="в ней есть товары"):
        await catalog.pool.execute("DELETE FROM mydb.categories WHERE id = $1", category_id)


async def test_live_product_in_child_blocks_parent_delete(catalog):
    """Живой товар у потомка отбивает удаление всей ветки.

    `categories.parent_id` стоит с ON DELETE CASCADE, то есть удаление корня
    доходит до потомка и триггер срабатывает уже на нём.
    """
    parent_id = await catalog.category(_name())
    child_id = await catalog.category(_name(), parent_id=parent_id)
    await catalog.product(child_id, soft_deleted=False)

    with pytest.raises(asyncpg.exceptions.RaiseError, match="в ней есть товары"):
        await catalog.pool.execute("DELETE FROM mydb.categories WHERE id = $1", parent_id)


# ──────────────────────────────────────────────────────────────
# Правило 2: имя уникально без учёта регистра
# ──────────────────────────────────────────────────────────────


async def test_name_conflict_ignores_letter_case(catalog):
    """«Клей» и «клей» — одно имя.

    Регистрозависимая уникальность была не защитой, а обходом: отказ на «Клей»
    закрывался вводом «клей», и в каталоге оставались два одинаковых раздела.
    """
    name = _name()
    await catalog.category(name)

    with pytest.raises(asyncpg.exceptions.UniqueViolationError):
        await catalog.category(name.lower())


# ──────────────────────────────────────────────────────────────
# Правило 3: витрина и то, что держит категорию, считаются по-разному
# ──────────────────────────────────────────────────────────────


async def test_live_count_sees_products_hidden_from_the_shop_window(catalog):
    """Снятый с публикации товар держит категорию, но на витрину не попадает.

    Ровно этот разрыв и делал экран лжецом: «0 тов.» в дереве при отказе
    сервера. Числа обязаны считаться разными запросами и расходиться честно.
    """
    category_id = await catalog.category(_name())
    await catalog.product(category_id, soft_deleted=False)
    await catalog.product(category_id, soft_deleted=False, published=False)
    await catalog.product(category_id, soft_deleted=True)

    repo = CategoryRepository(catalog.pool)
    live = await repo.get_live_product_counts()
    published = await repo.get_product_counts()

    assert live[category_id] == 2
    assert published.get(category_id, 0) == 1
