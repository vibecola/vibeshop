"""Скидки компаний: таблица mydb.company_discounts и набор выбранного (NEC-612, промокод БЛАГО).

Строка не правится на месте — замена закрывает действующую и вставляет новую,
потому что на id ссылаются снимки заказов. Набор выбранного (категории и
товары) принадлежит строке и вставляется для новой в той же транзакции.
"""

from datetime import datetime

import asyncpg

from app.repositories.activity_log import escape_like
from app.repositories.orders import PROMO_DISCOUNT_SQL

_COLUMNS = (
    "id, company_id, percent, scope, exclude_on_sale, ends_at, created_at, created_by_user_id, "
    "ended_at, end_reason"
)
# Размер набора закрытой строки — для журнала: «было 3 категории, стало 5».
_SELECTION_COUNTS = """
    (SELECT count(*) FROM mydb.company_discount_categories x
      WHERE x.discount_id = company_discounts.id)::int AS categories_count,
    (SELECT count(*) FROM mydb.company_discount_products x
      JOIN mydb.products p ON p.id = x.product_id
      WHERE x.discount_id = company_discounts.id AND p.deleted_at IS NULL)::int AS products_count
"""
# Живой товар компании — тот же, что видит оформление заказа.
_LIVE_PRODUCTS = """
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    WHERE pg.company_id = $1 AND p.deleted_at IS NULL AND pg.deleted_at IS NULL
"""


class CompanyDiscountRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def company_exists(self, company_id: int) -> bool:
        return bool(await self.pool.fetchval(
            "SELECT EXISTS (SELECT 1 FROM mydb.companies WHERE id = $1)", company_id
        ))

    async def get_active(self, company_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            f"""
            SELECT {_COLUMNS}
            FROM mydb.company_discounts
            WHERE company_id = $1 AND ended_at IS NULL AND (ends_at IS NULL OR ends_at > now())
            """,
            company_id,
        )

    async def replace(
        self,
        company_id: int,
        percent: int,
        scope: str,
        ends_at: datetime | None,
        user_id: int | None,
        *,
        exclude_on_sale: bool,
        category_ids: list[int],
        product_ids: list[int],
    ) -> tuple[asyncpg.Record | None, asyncpg.Record]:
        """Закрыть действующую скидку и поставить новую с её набором. → (прежняя, новая).

        Два одновременных вызова: второй не видит строку первого, его INSERT
        упирается в uq_company_discounts_active — UniqueViolationError уходит
        наверх, сервис отвечает 409.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                previous = await conn.fetchrow(
                    f"""
                    UPDATE mydb.company_discounts
                    SET ended_at = now(),
                        end_reason = CASE WHEN ends_at <= now() THEN 'expired' ELSE 'replaced' END
                    WHERE company_id = $1 AND ended_at IS NULL
                    RETURNING {_COLUMNS}, {_SELECTION_COUNTS}
                    """,
                    company_id,
                )
                created = await conn.fetchrow(
                    f"""
                    INSERT INTO mydb.company_discounts
                        (company_id, percent, scope, ends_at, created_by_user_id, exclude_on_sale)
                    VALUES ($1, $2, $3, $4, $5, $6)
                    RETURNING {_COLUMNS}
                    """,
                    company_id, percent, scope, ends_at, user_id, exclude_on_sale,
                )
                if category_ids:
                    await conn.execute(
                        """
                        INSERT INTO mydb.company_discount_categories (discount_id, category_id)
                        SELECT $1, x FROM unnest($2::int[]) AS x
                        """,
                        created["id"], category_ids,
                    )
                if product_ids:
                    await conn.execute(
                        """
                        INSERT INTO mydb.company_discount_products (discount_id, product_id)
                        SELECT $1, x FROM unnest($2::int[]) AS x
                        """,
                        created["id"], product_ids,
                    )
        # Прежняя строка могла быть уже просрочена, но ещё не закрыта проходом:
        # тогда её end_reason — 'expired', и сервис запишет это истечением.
        return previous, created

    async def get_selection(self, discount_id: int) -> tuple[list[asyncpg.Record], list[asyncpg.Record]]:
        """Набор строки: (категории, товары).

        Категория показывается живой — слитая превращается в цель, удалённая
        выпадает, ровно как её читает mydb.product_blago_promo. Удалённый товар
        тоже не показывается: на оформлении его нет.
        """
        categories = await self.pool.fetch(
            """
            SELECT DISTINCT c.id, c.name
            FROM mydb.company_discount_categories dc
            JOIN mydb.categories c ON c.id = mydb.live_category_id(dc.category_id)
            WHERE dc.discount_id = $1
            ORDER BY c.name, c.id
            """,
            discount_id,
        )
        products = await self.pool.fetch(
            """
            SELECT p.id, p.name, p.sku,
                   (p.old_price IS NOT NULL AND p.old_price > p.price) AS on_sale
            FROM mydb.company_discount_products dp
            JOIN mydb.products p ON p.id = dp.product_id
            WHERE dp.discount_id = $1 AND p.deleted_at IS NULL
            ORDER BY p.name, p.id
            """,
            discount_id,
        )
        return list(categories), list(products)

    async def list_category_options(self, company_id: int) -> list[asyncpg.Record]:
        """Дерево для выбора: категории с живыми товарами компании и все их предки.

        Каждая категория с товарами отдаёт своё число вверх по цепочке предков,
        сумма по категории — товары всего её поддерева. Один запрос на всё дерево.

        `on_sale_count` — те из них, у кого своя акция (`old_price` выше цены):
        при флажке «без своей акции» раздел их не даёт, и экран вычитает их из
        оценки, иначе раздел из одних акционных обещал бы скидку на все товары.
        """
        return list(await self.pool.fetch(
            f"""
            WITH RECURSIVE own AS (
                SELECT pg.category_id AS id, count(*) AS n,
                       count(*) FILTER (
                           WHERE p.old_price IS NOT NULL AND p.old_price > p.price
                       ) AS s
                {_LIVE_PRODUCTS}
                  AND pg.category_id IS NOT NULL
                GROUP BY pg.category_id
            ),
            up(id, n, s, depth) AS (
                SELECT id, n, s, 0 FROM own
                UNION ALL
                SELECT c.parent_id, up.n, up.s, up.depth + 1
                FROM up JOIN mydb.categories c ON c.id = up.id
                WHERE c.parent_id IS NOT NULL AND up.depth < 20
            )
            SELECT c.id, c.name, c.parent_id, sum(up.n)::int AS products_count,
                   sum(up.s)::int AS on_sale_count
            FROM up
            JOIN mydb.categories c ON c.id = up.id
            GROUP BY c.id, c.name, c.parent_id
            ORDER BY c.name, c.id
            """,
            company_id,
        ))

    async def uncategorized_product_ids(self, company_id: int, product_ids: list[int]) -> list[int]:
        """Те из присланных товаров компании, чья группа без категории.

        Такой товар не выходит на витрину и купить его нельзя, поэтому и
        выбирать его в промокод незачем.
        """
        rows = await self.pool.fetch(
            """
            SELECT p.id
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE p.id = ANY($2::int[]) AND pg.company_id = $1
              AND pg.category_id IS NULL
            ORDER BY p.id
            """,
            company_id, product_ids,
        )
        return [r["id"] for r in rows]

    async def foreign_product_ids(self, company_id: int, product_ids: list[int]) -> list[int]:
        """Те из присланных id, что не живые товары этой компании."""
        rows = await self.pool.fetch(
            """
            SELECT x AS id
            FROM unnest($2::int[]) AS x
            WHERE NOT EXISTS (
                SELECT 1
                FROM mydb.products p
                JOIN mydb.productgroup pg ON pg.id = p.group_id
                WHERE p.id = x AND pg.company_id = $1
                  AND p.deleted_at IS NULL AND pg.deleted_at IS NULL
            )
            ORDER BY x
            """,
            company_id, product_ids,
        )
        return [row["id"] for row in rows]

    async def missing_category_ids(self, category_ids: list[int]) -> list[int]:
        """Те из присланных id, что не превращаются в живую категорию (слитая — превращается)."""
        rows = await self.pool.fetch(
            """
            SELECT x AS id
            FROM unnest($1::int[]) AS x
            WHERE mydb.live_category_id(x) IS NULL
            ORDER BY x
            """,
            category_ids,
        )
        return [row["id"] for row in rows]

    async def cancel(self, company_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            f"""
            UPDATE mydb.company_discounts
            SET ended_at = now(), end_reason = 'cancelled'
            WHERE company_id = $1 AND ended_at IS NULL AND (ends_at IS NULL OR ends_at > now())
            RETURNING {_COLUMNS}, {_SELECTION_COUNTS}
            """,
            company_id,
        )

    async def list_history(
        self, company_id: int, limit: int, offset: int
    ) -> tuple[list[asyncpg.Record], int]:
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS}
            FROM mydb.company_discounts
            WHERE company_id = $1
            ORDER BY created_at DESC, id DESC
            LIMIT $2 OFFSET $3
            """,
            company_id, limit, offset,
        )
        total = await self.pool.fetchval(
            "SELECT count(*) FROM mydb.company_discounts WHERE company_id = $1", company_id
        )
        return list(rows), int(total or 0)

    async def summary(
        self, status: str, query: str | None, limit: int, offset: int
    ) -> list[asyncpg.Record]:
        """Строки скидок всех компаний со счётчиками набора и заказов с промокодом за 30 дней.

        total_count в каждой строке — число строк до LIMIT. Нагрузочные и
        удалённые заказы не считаются: прогон k6 не должен читаться как спрос.
        """
        conditions = []
        args: list = [limit, offset]
        if status == "active":
            conditions.append("cd.ended_at IS NULL AND (cd.ends_at IS NULL OR cd.ends_at > now())")
        if query and query.strip():
            args.append(f"%{escape_like(query.strip())}%")
            conditions.append(f"c.name ILIKE ${len(args)}")
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        return list(await self.pool.fetch(
            f"""
            SELECT cd.id, cd.company_id, c.name AS company_name, cd.percent, cd.scope,
                   cd.exclude_on_sale, cd.ends_at, cd.created_at, cd.created_by_user_id,
                   cd.ended_at, cd.end_reason,
                   COALESCE(u.user_type = 'admin', false) AS created_by_is_admin,
                   (SELECT count(*) FROM mydb.company_discount_categories x
                     WHERE x.discount_id = cd.id)::int AS categories_count,
                   (SELECT count(*) FROM mydb.company_discount_products x
                     JOIN mydb.products p ON p.id = x.product_id
                     WHERE x.discount_id = cd.id AND p.deleted_at IS NULL)::int AS products_count,
                   COALESCE(promo.orders, 0)::int AS orders_30d,
                   COALESCE(promo.discount, 0) AS promo_discount_30d,
                   COUNT(*) OVER () AS total_count
            FROM mydb.company_discounts cd
            JOIN mydb.companies c ON c.id = cd.company_id
            LEFT JOIN mydb.users u ON u.id = cd.created_by_user_id
            LEFT JOIN LATERAL (
                SELECT count(*) AS orders, SUM({PROMO_DISCOUNT_SQL}) AS discount
                FROM orders.orders o
                WHERE o.company_id = cd.company_id
                  AND o.promo_code IS NOT NULL
                  -- Код ложится на все заказы оформления, где его ввели, и на
                  -- заказ этой компании тоже, даже если ни одна её строка не
                  -- подешевела: такой заказ промокоду не обязан.
                  AND {PROMO_DISCOUNT_SQL} IS NOT NULL
                  AND o.created_at > now() - interval '30 days'
                  AND o.deleted_at IS NULL
                  AND NOT o.is_load_test
            ) promo ON true
            {where}
            ORDER BY (cd.ended_at IS NULL) DESC, cd.created_at DESC, cd.id DESC
            LIMIT $1 OFFSET $2
            """,
            *args,
        ))

    async def count_affected(self, company_id: int) -> int:
        """На сколько живых товаров компании промокод распространяется сейчас.

        Та же формула, что в mydb.product_blago_promo, но одним проходом:
        функция на каждую строку каталога (у поставщика 60 тысяч товаров)
        обходит предков категории и резолвит каждую выбранную категорию на
        каждой паре. Здесь выбор резолвится один раз, раскрывается в поддеревья
        одним рекурсивным запросом, а товары сверяются с готовым множеством.
        Равенство с функцией держит тест в test_blago_promo_integration.py.
        """
        return int(await self.pool.fetchval(
            f"""
            WITH RECURSIVE d AS (
                SELECT id, percent, scope, exclude_on_sale
                FROM mydb.company_discounts
                WHERE company_id = $1 AND ended_at IS NULL AND (ends_at IS NULL OR ends_at > now())
            ),
            picked AS (
                SELECT DISTINCT mydb.live_category_id(dc.category_id) AS id
                FROM mydb.company_discount_categories dc
                JOIN d ON d.id = dc.discount_id
            ),
            tree(id, depth) AS (
                SELECT id, 0 FROM picked WHERE id IS NOT NULL
                UNION
                SELECT c.id, tree.depth + 1
                FROM tree JOIN mydb.categories c ON c.parent_id = tree.id
                WHERE tree.depth < 20
            )
            SELECT count(*)
            {_LIVE_PRODUCTS}
              AND EXISTS (
                  SELECT 1 FROM d
                  WHERE p.price > 0
                    -- Копеечный товар, округлившийся до нуля, в промо не входит.
                    AND round(p.price * (100 - d.percent) / 100.0, 2) > 0
                    AND (
                        -- Явный выбор сильнее флажка «без акционных».
                        EXISTS (SELECT 1 FROM mydb.company_discount_products dp
                                WHERE dp.discount_id = d.id AND dp.product_id = p.id)
                        OR (
                            NOT (d.exclude_on_sale AND p.old_price IS NOT NULL AND p.old_price > p.price)
                            AND (d.scope = 'all' OR pg.category_id IN (SELECT id FROM tree))
                        )
                    )
              )
            """,
            company_id,
        ) or 0)

    async def expire_due(self) -> list[asyncpg.Record]:
        """Закрыть все просроченные скидки одним запросом."""
        return list(await self.pool.fetch(
            f"""
            UPDATE mydb.company_discounts
            SET ended_at = now(), end_reason = 'expired'
            WHERE ended_at IS NULL AND ends_at <= now()
            RETURNING {_COLUMNS}
            """
        ))
