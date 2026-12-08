import asyncio
import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

import asyncpg
from asyncpg import UniqueViolationError

from app.repositories.cart_pricing import fetch_orderable_products
from app.repositories.notification_settings import new_order_cell_sql
from app.utils.blago_promo import PROMO_CODE, PricedLine, normalize_promo_code, price_lines, to_kopecks

# Сколько рублей снял с заказа промокод: разница снимка «до скидки» и цены позиции.
# NULL, если позиций со скидкой нет. Позиции удаляются физически, поэтому фильтра
# мягкого удаления нет (как в _recalculate_total_amount). Ключ `?` ловит только
# промо-снимки: у старого заказа №98 скидка лежит под company_discount_* и сюда не входит.
PROMO_DISCOUNT_SQL = """(SELECT round(SUM(((oi.product_snapshot->>'price_before_promo')::numeric - oi.unit_price)
                                          * oi.quantity), 2)
                           FROM orders.order_items oi
                          WHERE oi.order_id = o.id AND oi.product_snapshot ? 'price_before_promo')"""

# Цена «до скидки» позиции из снимка; снимки до промокода хранили её под ключом скидки компании.
_PRICE_BEFORE_PROMO_SQL = (
    "COALESCE({a}.product_snapshot->>'price_before_promo', {a}.product_snapshot->>'price_before_company_discount')"
)


class OrdersRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @staticmethod
    def _json_decimal(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    @staticmethod
    async def _log_item_change(
        conn,
        *,
        order_id: int,
        change_type: str,
        product_id: int | None,
        product_name_snapshot: str | None,
        old_quantity: Decimal | None,
        new_quantity: Decimal | None,
        changed_by_company_user_id: int,
        comment: str | None,
    ) -> None:
        await conn.execute(
            """
            INSERT INTO orders.order_item_changes
                (order_id, change_type, product_id, product_name_snapshot,
                 old_quantity, new_quantity, changed_by_company_user_id, comment)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            order_id, change_type, product_id, product_name_snapshot,
            old_quantity, new_quantity, changed_by_company_user_id, comment,
        )

    # mydb.products.quantity — величина ознакомительная, склад мы не ведём:
    # заказы её не списывают и не возвращают, поэтому здесь нет ни резервирования,
    # ни блокировки строк товара FOR UPDATE (гонки на остатке не существует).
    #
    # Правку состава заказа она больше и не ограничивает. Число это компания
    # заполняет сама и обновляет когда придётся, а заказ собирает менеджер,
    # который в этот момент говорит с клиентом и остаток видит лучше базы.
    # Отказ «недостаточно товара на складе» останавливал сборку ссылкой на
    # цифру, которой никто не управляет, и обойти его было нечем: позицию не
    # добавить и количество не поднять. Проверка осталась только на оформлении
    # заказа покупателем — там за той же цифрой стоит обещание клиенту.

    def _snapshot_product(self, row: asyncpg.Record | dict, line: PricedLine | None = None) -> dict[str, Any]:
        snapshot = {
            "id": row["id"],
            "company_id": row["company_id"],
            "group_id": row["group_id"],
            "sku": row["sku"],
            "name": row["name"],
            "price": self._json_decimal(line.price if line is not None else row["price"]),
            "old_price": self._json_decimal(row["old_price"]),
            "discount_percent": row["discount_percent"],
            "description": row["description"],
            "unit": row["unit"],
            "brand": row["brand"],
            "about_product": row["about_product"],
            "equipment": row["equipment"],
            "warranty": row["warranty"],
            "extra_info": row["extra_info"],
            "avatar_url": row["avatar_url"],
        }
        # Промокод БЛАГО: price выше уже со скидкой. Ключей нет, если строка
        # скидку не получила, — как у снимков до её появления.
        if line is not None and line.price_before_promo is not None:
            snapshot["promo_code"] = line.promo.get("code", PROMO_CODE)
            snapshot["promo_percent"] = line.promo["percent"]
            snapshot["promo_discount_id"] = line.promo["id"]
            snapshot["price_before_promo"] = self._json_decimal(line.price_before_promo)
        return snapshot

    async def checkout_customer_orders(
        self,
        *,
        customer_id: int,
        customer_name: str | None,
        checkout_idempotency_key: str,
        order_type: str,
        delivery_address: str | None,
        delivery_coordinates: tuple[float, float] | None,
        phone: str,
        customer_comment: str | None,
        items: list[dict],
        is_load_test: bool = False,
        promo_code: str | None = None,
    ) -> list[dict]:
        promo_code = normalize_promo_code(promo_code)
        quantity_by_product: dict[int, Decimal] = defaultdict(Decimal)
        for item in items:
            quantity_by_product[item["product_id"]] += item["quantity"]
        product_ids = list(quantity_by_product)

        async with self.pool.acquire() as conn:
            async with conn.transaction():
                duplicate_order_id = await conn.fetchval(
                    """
                    SELECT id
                    FROM orders.orders
                    WHERE customer_id = $1
                      AND checkout_idempotency_key = $2
                      AND deleted_at IS NULL
                    LIMIT 1
                    """,
                    customer_id,
                    checkout_idempotency_key,
                )
                if duplicate_order_id is not None:
                    raise ValueError("Заказ с таким ключом идемпотентности уже создан")

                # Тот же выбор и тот же расчёт, что в корзине: сумма заказа не
                # может разойтись с суммой, показанной до оформления.
                products = await fetch_orderable_products(conn, product_ids)
                lines = {line.product_id: line for line in price_lines(products, quantity_by_product, promo_code)}
                found_ids = {row["id"] for row in products}
                if found_ids != set(product_ids):
                    missing = sorted(set(product_ids) - found_ids)
                    raise ValueError(f"Товары недоступны для заказа: {missing}")

                grouped: dict[int, list] = defaultdict(list)
                for product in products:
                    requested_quantity = quantity_by_product[product["id"]]
                    stock_quantity = product["quantity"]
                    if stock_quantity is not None and stock_quantity < requested_quantity:
                        raise ValueError(
                            f"Недостаточно товара для заказа: product_id={product['id']}"
                        )
                    grouped[product["company_id"]].append(product)

                created_orders = []
                for company_id in sorted(grouped):
                    company_products = grouped[company_id]
                    total_amount = Decimal("0")
                    promo_discount = Decimal("0")
                    promo_applied = False
                    item_rows = []

                    for product in company_products:
                        quantity = quantity_by_product[product["id"]]
                        line = lines[product["id"]]
                        unit_price = line.price
                        line_total = unit_price * quantity if unit_price is not None else None
                        if line_total is not None:
                            total_amount += line_total
                        if line.price_before_promo is not None:
                            promo_applied = True
                            promo_discount += (line.price_before_promo - unit_price) * quantity
                        item_rows.append((
                            product["id"],
                            quantity,
                            unit_price,
                            line_total,
                            self._snapshot_product(product, line),
                        ))

                    # Номер заказа у компании — своя нумерация с единицы, а не
                    # orders.id. Инкремент идёт в этой же транзакции: откат
                    # checkout'а возвращает номер, и дыр в нумерации не остаётся.
                    company_order_number = await conn.fetchval(
                        """
                        INSERT INTO orders.company_order_counters (company_id, last_number)
                        VALUES ($1, 1)
                        ON CONFLICT (company_id) DO UPDATE
                            SET last_number = company_order_counters.last_number + 1,
                                updated_at  = NOW()
                        RETURNING last_number
                        """,
                        company_id,
                    )

                    try:
                        order = await conn.fetchrow(
                            """
                            INSERT INTO orders.orders
                                (
                                    customer_id, company_id, checkout_idempotency_key,
                                    status, type, customer_name,
                                    delivery_address, delivery_geo, phone,
                                    customer_comment, total_amount, is_load_test,
                                    company_order_number, promo_code
                                )
                            VALUES (
                                $1, $2, $3, 'new', $4, $5, $6,
                                CASE
                                    WHEN $7::float8 IS NULL OR $8::float8 IS NULL THEN NULL
                                    ELSE ST_SetSRID(
                                        ST_MakePoint($7::float8, $8::float8),
                                        4326
                                    )::geography
                                END,
                                $9, $10, $11, $12, $13, $14
                            )
                            RETURNING id, company_order_number
                            """,
                            customer_id,
                            company_id,
                            checkout_idempotency_key,
                            order_type,
                            customer_name,
                            delivery_address,
                            delivery_coordinates[0] if delivery_coordinates else None,
                            delivery_coordinates[1] if delivery_coordinates else None,
                            phone,
                            customer_comment,
                            total_amount,
                            is_load_test,
                            company_order_number,
                            promo_code if promo_code == PROMO_CODE else None,
                        )
                    except UniqueViolationError as exc:
                        idem_constraint = "idx_orders_customer_checkout_company_idempotency_key"
                        if getattr(exc, "constraint_name", None) == idem_constraint:
                            raise ValueError(
                                "Заказ с таким ключом идемпотентности уже создан"
                            ) from exc
                        raise
                    order_id = order["id"]

                    await conn.executemany(
                        """
                        INSERT INTO orders.order_items
                            (
                                order_id, product_id, quantity,
                                unit_price, line_total, product_snapshot
                            )
                        VALUES ($1, $2, $3, $4, $5, $6)
                        """,
                        [
                            (order_id, product_id, quantity, unit_price, line_total, snapshot)
                            for product_id, quantity, unit_price, line_total, snapshot in item_rows
                        ],
                    )
                    await conn.execute(
                        """
                        INSERT INTO orders.order_status_history
                            (
                                order_id, from_status, to_status, changed_by_role,
                                changed_by_customer_id
                            )
                        VALUES ($1, NULL, 'new', 'customer', $2)
                        """,
                        order_id,
                        customer_id,
                    )
                    created_orders.append({
                        "order_id": order_id,
                        "company_order_number": order["company_order_number"],
                        "company_id": company_id,
                        "items_count": len(company_products),
                        # Как прочтёт заказ база: total_amount — numeric(14, 2),
                        # скидка — round() в PROMO_DISCOUNT_SQL.
                        "total_amount": to_kopecks(total_amount),
                        "promo_discount": to_kopecks(promo_discount) if promo_applied else None,
                    })

                return created_orders

    async def get_order_notification(self, order_id: int) -> dict | None:
        """Данные заказа для письма компании о новом заказе.

        Читается уже записанный заказ, а не то, что было в памяти на checkout:
        состав берётся из product_snapshot, то есть письмо показывает ровно то,
        что зафиксировано в заказе. Адрес получателя — почта владельца компании
        (`mydb.users.email` по `companies.user_id`); отдельного контакта для
        уведомлений у компании нет.
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT
                o.id,
                o.company_order_number,
                o.status,
                o.type,
                o.customer_name,
                -- o.phone намеренно не выбирается: телефон покупателя в письмо
                -- не идёт, и тянуть его в память (а оттуда в трейсы Sentry)
                -- незачем. Понадобится другому письму — добавить строкой.
                o.delivery_address,
                o.delivery_date,
                o.customer_comment,
                o.total_amount,
                o.promo_code,
                {PROMO_DISCOUNT_SQL} AS promo_discount,
                o.created_at,
                c.id   AS company_id,
                c.name AS company_name,
                {new_order_cell_sql("c.user_id", "email")} AS notifications_enabled,
                {new_order_cell_sql("c.user_id", "push")} AS push_enabled,
                -- Логин владельца: по нему находятся устройства, подписанные на
                -- уведомления о заказах (mydb.push_subscriptions, NEC-456).
                c.user_id AS owner_user_id,
                u.email AS recipient_email,
                COALESCE((
                    SELECT JSONB_AGG(item ORDER BY ord)
                      FROM (
                          SELECT JSONB_BUILD_OBJECT(
                              'name', oi.product_snapshot->>'name',
                              'sku', oi.product_snapshot->>'sku',
                              'unit', oi.product_snapshot->>'unit',
                              'quantity', oi.quantity::text,
                              'unit_price', oi.unit_price::text,
                              'line_total', oi.line_total::text,
                              'price_before_promo', {_PRICE_BEFORE_PROMO_SQL.format(a='oi')},
                              'promo_percent', oi.product_snapshot->>'promo_percent'
                          ) AS item,
                          oi.id AS ord
                          FROM orders.order_items oi
                          WHERE oi.order_id = o.id
                      ) sub
                ), '[]'::jsonb) AS items
            FROM orders.orders o
            JOIN mydb.companies c ON c.id = o.company_id
            JOIN mydb.users u ON u.id = c.user_id
            WHERE o.id = $1
              AND o.deleted_at IS NULL
            """,
            order_id,
        )
        return dict(row) if row else None

    async def get_company_orders_list(
        self,
        *,
        company_id: int,
        q: str | None,
        status: str | None,
        has_callback: bool | None,
        limit: int,
        offset: int,
        active: bool | None = None,
    ) -> tuple[list[dict], int, dict]:
        pattern = f"%{q}%" if q else None
        # Нормализуем телефон: срезаем +7 или 8 с начала, чтобы +79991234567 и 89991234567 матчились одинаково
        phone_pattern = f"%{re.sub(r'^\+?[78]', '', q)}%" if q else None

        rows, stats_row = await asyncio.gather(
            self.pool.fetch(
                rf"""
                SELECT
                    o.id, o.company_order_number, o.customer_id, o.company_id,
                    o.status, o.type,
                    COALESCE(o.customer_name, oa.full_name) AS customer_name,
                    o.delivery_address,
                    ST_AsText(o.delivery_geo::geometry) AS delivery_geo,
                    o.delivery_date, o.phone, o.customer_comment, o.manager_comment,
                    o.total_amount, o.callback_scheduled_at, o.created_at, o.updated_at,
                    o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount,
                    COUNT(*) OVER () AS total_count
                FROM orders.orders o
                LEFT JOIN customer.oauth_accounts oa ON oa.id = o.customer_id
                WHERE o.company_id = $1
                  AND o.deleted_at IS NULL
                  AND ($2::text IS NULL
                       OR COALESCE(o.customer_name, oa.full_name) ILIKE $2
                       OR (REGEXP_REPLACE(o.phone, '^\+?[78]', '') ILIKE $3
                           AND o.status != 'new'))
                  AND ($4::text IS NULL OR o.status = $4)
                  AND ($5::boolean IS NULL
                       OR ($5 = TRUE  AND o.callback_scheduled_at IS NOT NULL)
                       OR ($5 = FALSE AND o.callback_scheduled_at IS NULL))
                  AND ($8::boolean IS NULL
                       OR ($8 = TRUE  AND o.status NOT IN ('completed', 'cancelled'))
                       OR ($8 = FALSE AND o.status IN ('completed', 'cancelled')))
                ORDER BY o.updated_at DESC, o.id DESC
                LIMIT $6 OFFSET $7
                """,
                company_id, pattern, phone_pattern, status, has_callback, limit, offset, active,
            ),
            self.pool.fetchrow(
                """
                SELECT
                    COUNT(*) FILTER (
                        WHERE status = 'new'
                    )::int AS new,
                    COUNT(*) FILTER (
                        WHERE status IN ('awaiting_call', 'callback_scheduled')
                          AND callback_scheduled_at IS NULL
                    )::int AS awaiting_call,
                    COUNT(*) FILTER (
                        WHERE callback_scheduled_at IS NOT NULL
                    )::int AS callback,
                    COUNT(*) FILTER (
                        WHERE status IN ('preparing', 'ready_for_pickup', 'in_delivery')
                    )::int AS in_work,
                    COUNT(*) FILTER (
                        WHERE status = 'completed'
                    )::int AS completed,
                    COUNT(*) FILTER (
                        WHERE status != 'cancelled'
                    )::int AS total_active
                FROM orders.orders
                WHERE company_id = $1 AND deleted_at IS NULL
                """,
                company_id,
            ),
        )
        total = int(rows[0]["total_count"]) if rows else 0
        return [dict(row) for row in rows], total, dict(stats_row)

    async def get_customer_orders_list(
        self,
        *,
        customer_id: int,
        limit: int,
        offset: int,
    ) -> tuple[list[dict], int]:
        rows = await self.pool.fetch(
            f"""
            SELECT
                o.id, o.company_order_number, o.status, o.type, o.total_amount, o.created_at,
                o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount,
                c.id   AS company_id,
                c.name AS company_name,
                COALESCE(c.logo_thumbnail, c.logo) AS company_logo_thumbnail,
                (SELECT COUNT(oi.id)::int
                   FROM orders.order_items oi
                  WHERE oi.order_id = o.id) AS items_count,
                COALESCE((
                    SELECT JSONB_AGG(item ORDER BY (item->>'line_total')::numeric DESC NULLS LAST)
                      FROM (
                          SELECT JSONB_BUILD_OBJECT(
                              'name',       oi3.product_snapshot->>'name',
                              'quantity',   oi3.quantity::text,
                              'unit',       oi3.product_snapshot->>'unit',
                              'line_total', oi3.line_total::text,
                              'avatar_url', oi3.product_snapshot->>'avatar_url',
                              'price_before_promo', {_PRICE_BEFORE_PROMO_SQL.format(a='oi3')}
                          ) AS item
                          FROM orders.order_items oi3
                         WHERE oi3.order_id = o.id
                         ORDER BY oi3.line_total DESC NULLS LAST, oi3.id ASC
                         LIMIT 3
                      ) sub
                ), '[]'::jsonb) AS items
            FROM orders.orders o
            JOIN mydb.companies c ON c.id = o.company_id
            WHERE o.customer_id = $1
              AND o.deleted_at IS NULL
            ORDER BY o.created_at DESC, o.id DESC
            LIMIT $2 OFFSET $3
            """,
            customer_id, limit, offset,
        )
        total = await self.pool.fetchval(
            """
            SELECT COUNT(*)::int FROM orders.orders
            WHERE customer_id = $1 AND deleted_at IS NULL
            """,
            customer_id,
        )
        result = []
        for row in rows:
            d = dict(row)
            result.append({
                "id": d["id"],
                "company_order_number": d["company_order_number"],
                "status": d["status"],
                "type": d["type"],
                "total_amount": d["total_amount"],
                "promo_code": d["promo_code"],
                "promo_discount": d["promo_discount"],
                "created_at": d["created_at"],
                "items_count": d["items_count"],
                "items": d["items"] or [],
                "company": {
                    "id": d["company_id"],
                    "name": d["company_name"],
                    "logo_thumbnail": d["company_logo_thumbnail"],
                },
            })
        return result, int(total or 0)

    async def get_customer_order_detail(self, *, order_id: int, customer_id: int) -> dict | None:
        order = await self.pool.fetchrow(
            f"""
            SELECT o.id, o.company_order_number, o.customer_id, o.company_id, o.status, o.type,
                   COALESCE(o.customer_name, oa.full_name) AS customer_name,
                   o.delivery_address, ST_AsText(o.delivery_geo::geometry) AS delivery_geo,
                   o.delivery_date,
                   o.phone, o.customer_comment, o.manager_comment, o.total_amount,
                   o.callback_scheduled_at, o.created_at, o.updated_at,
                   o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
            FROM orders.orders o
            LEFT JOIN customer.oauth_accounts oa ON oa.id = o.customer_id
            WHERE o.id = $1 AND o.customer_id = $2 AND o.deleted_at IS NULL
            """,
            order_id,
            customer_id,
        )
        if not order:
            return None
        return await self._hydrate_order_detail(dict(order))

    async def get_order_meta(self, *, order_id: int, company_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT status, type, customer_id FROM orders.orders
            WHERE id = $1 AND company_id = $2 AND deleted_at IS NULL
            """,
            order_id,
            company_id,
        )
        return dict(row) if row else None

    async def update_company_order(
        self,
        *,
        order_id: int,
        company_id: int,
        updates: dict,
    ) -> dict | None:
        _ALLOWED_FIELDS = {"delivery_date", "manager_comment"}
        filtered = {k: v for k, v in updates.items() if k in _ALLOWED_FIELDS}
        if not filtered:
            return None

        set_parts = []
        params: list = [order_id, company_id]
        for field, value in filtered.items():
            params.append(value)
            set_parts.append(f"{field} = ${len(params)}")
        set_parts.append("updated_at = NOW()")

        row = await self.pool.fetchrow(
            f"""
            UPDATE orders.orders AS o
               SET {", ".join(set_parts)}
             WHERE o.id = $1
               AND o.company_id = $2
               AND o.deleted_at IS NULL
         RETURNING o.id, o.company_order_number, o.customer_id, o.company_id, o.status, o.type, o.customer_name,
                   o.delivery_address, ST_AsText(o.delivery_geo::geometry) AS delivery_geo,
                   o.delivery_date,
                   o.phone, o.customer_comment, o.manager_comment, o.total_amount,
                   o.callback_scheduled_at, o.created_at, o.updated_at,
                   o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
            """,
            *params,
        )
        if not row:
            return None
        return await self._hydrate_order_detail(dict(row))

    async def get_company_order_detail(self, *, order_id: int, company_id: int) -> dict | None:
        order = await self.pool.fetchrow(
            f"""
            SELECT o.id, o.company_order_number, o.customer_id, o.company_id, o.status, o.type,
                   COALESCE(o.customer_name, oa.full_name) AS customer_name,
                   o.delivery_address, ST_AsText(o.delivery_geo::geometry) AS delivery_geo,
                   o.delivery_date,
                   o.phone, o.customer_comment, o.manager_comment, o.total_amount,
                   o.callback_scheduled_at, o.created_at, o.updated_at,
                   o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
            FROM orders.orders o
            LEFT JOIN customer.oauth_accounts oa ON oa.id = o.customer_id
            WHERE o.id = $1 AND o.company_id = $2 AND o.deleted_at IS NULL
            """,
            order_id,
            company_id,
        )
        if not order:
            return None
        return await self._hydrate_order_detail(dict(order))

    async def get_order_detail_any_company(self, *, order_id: int) -> dict | None:
        """Карточка заказа без проверки владения — для админского раздела.

        Тот же формат, что у кабинетной `get_company_order_detail`, и то же
        наполнение: вторая форма карточки разошлась бы с первой на первом же
        новом поле. Отличие ровно одно — в условии нет company_id, потому что
        админ смотрит заказы всей площадки. Проверку роли делает сервис.
        """
        order = await self.pool.fetchrow(
            f"""
            SELECT o.id, o.company_order_number, o.customer_id, o.company_id, o.status, o.type,
                   COALESCE(o.customer_name, oa.full_name) AS customer_name,
                   o.delivery_address, ST_AsText(o.delivery_geo::geometry) AS delivery_geo,
                   o.delivery_date,
                   o.phone, o.customer_comment, o.manager_comment, o.total_amount,
                   o.callback_scheduled_at, o.created_at, o.updated_at,
                   o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
            FROM orders.orders o
            LEFT JOIN customer.oauth_accounts oa ON oa.id = o.customer_id
            WHERE o.id = $1 AND o.deleted_at IS NULL
            """,
            order_id,
        )
        if not order:
            return None
        return await self._hydrate_order_detail(dict(order))

    async def cancel_customer_order(
        self,
        *,
        order_id: int,
        customer_id: int,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                old_status = await conn.fetchval(
                    """
                    SELECT status FROM orders.orders
                    WHERE id = $1
                      AND customer_id = $2
                      AND status IN ('new', 'awaiting_call')
                      AND deleted_at IS NULL
                    FOR UPDATE
                    """,
                    order_id,
                    customer_id,
                )
                if old_status is None:
                    return None

                row = await conn.fetchrow(
                    f"""
                    UPDATE orders.orders AS o
                       SET status = 'cancelled',
                           callback_scheduled_at = NULL,
                           updated_at = NOW()
                     WHERE id = $1
                       AND customer_id = $2
                       AND deleted_at IS NULL
                 RETURNING id, company_order_number, customer_id, company_id, status, type, customer_name,
                           delivery_address,
                           ST_AsText(delivery_geo::geometry) AS delivery_geo,
                           delivery_date,
                           phone, customer_comment, manager_comment, total_amount,
                           callback_scheduled_at, created_at, updated_at,
                           o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
                    """,
                    order_id,
                    customer_id,
                )

                await conn.execute(
                    """
                    INSERT INTO orders.order_status_history
                        (
                            order_id, from_status, to_status, changed_by_role,
                            changed_by_customer_id
                        )
                    VALUES ($1, $2, 'cancelled', 'customer', $3)
                    """,
                    order_id,
                    old_status,
                    customer_id,
                )
                return dict(row)

    async def count_company_active_orders(self, company_id: int) -> int:
        """Незавершённые заказы компании — те, что отменит удаление её аккаунта."""
        return await self.pool.fetchval(
            """
            SELECT COUNT(*)::int FROM orders.orders
             WHERE company_id = $1
               AND deleted_at IS NULL
               AND status NOT IN ('completed', 'cancelled')
            """,
            company_id,
        )

    async def cancel_company_active_orders(self, *, company_id: int, user_id: int) -> int:
        """Отменить все незавершённые заказы компании. Возвращает их число.

        Зовётся удалением аккаунта: компания уходит с витрины, и выполнять
        принятые заказы больше некому. Без отмены покупатель ждал бы звонка от
        продавца, которого уже нет, а заказ висел бы «новым» вечно. В истории
        отмена записана от имени компании: это её решение, окно удаления
        предупреждает о нём до нажатия.
        """
        result = await self.pool.execute(
            """
            WITH old AS (
                SELECT id, status
                  FROM orders.orders
                 WHERE company_id = $1
                   AND deleted_at IS NULL
                   AND status NOT IN ('completed', 'cancelled')
                   FOR UPDATE
            ), cancelled AS (
                UPDATE orders.orders o
                   SET status = 'cancelled',
                       callback_scheduled_at = NULL,
                       updated_at = NOW()
                  FROM old
                 WHERE o.id = old.id
             RETURNING o.id, old.status AS from_status
            )
            INSERT INTO orders.order_status_history
                (order_id, from_status, to_status, changed_by_role, changed_by_company_user_id)
            SELECT id, from_status, 'cancelled', 'company', $2 FROM cancelled
            """,
            company_id,
            user_id,
        )
        return int(result.split()[-1])

    async def _hydrate_order_detail(self, order: dict) -> dict:
        order_id = order["id"]
        customer_id = order["customer_id"]
        company_id = order["company_id"]

        (
            item_rows,
            history_rows,
            history_count,
            call_rows,
            calls_count,
            item_change_rows,
            item_changes_count,
            other_rows,
            company_row,
        ) = await asyncio.gather(
            self.pool.fetch(
                """
                SELECT id, product_id, quantity, unit_price, line_total, product_snapshot, created_at
                FROM orders.order_items
                WHERE order_id = $1
                ORDER BY id
                """,
                order_id,
            ),
            self.pool.fetch(
                """
                SELECT id, order_id, from_status, to_status, changed_by_role,
                       changed_by_company_user_id, changed_by_customer_id, comment, call_id, created_at
                FROM orders.order_status_history
                WHERE order_id = $1
                ORDER BY created_at DESC, id DESC
                LIMIT 5
                """,
                order_id,
            ),
            self.pool.fetchval(
                "SELECT COUNT(*)::int FROM orders.order_status_history WHERE order_id = $1",
                order_id,
            ),
            self.pool.fetch(
                """
                SELECT id, order_id, company_user_id, called_at, result, callback_at, note, created_at
                FROM orders.order_calls
                WHERE order_id = $1
                ORDER BY called_at DESC, id DESC
                LIMIT 5
                """,
                order_id,
            ),
            self.pool.fetchval(
                "SELECT COUNT(*)::int FROM orders.order_calls WHERE order_id = $1",
                order_id,
            ),
            self.pool.fetch(
                """
                SELECT id, order_id, change_type, product_id, product_name_snapshot,
                       old_quantity, new_quantity, changed_by_company_user_id, comment, created_at
                FROM orders.order_item_changes
                WHERE order_id = $1
                ORDER BY created_at DESC, id DESC
                LIMIT 5
                """,
                order_id,
            ),
            self.pool.fetchval(
                "SELECT COUNT(*)::int FROM orders.order_item_changes WHERE order_id = $1",
                order_id,
            ),
            self.pool.fetch(
                """
                WITH ranked AS (
                    SELECT id, ROW_NUMBER() OVER (
                        ORDER BY created_at ASC, id ASC
                    ) AS seq
                    FROM orders.orders
                    WHERE customer_id = $1
                      AND company_id = $2
                      AND deleted_at IS NULL
                )
                SELECT
                    o.id, o.company_order_number, o.status, o.created_at, o.total_amount,
                    r.seq::int AS sequence_number,
                    (SELECT COUNT(*)::int FROM orders.orders
                     WHERE customer_id = $1 AND company_id = $2 AND id != $3 AND deleted_at IS NULL
                    ) AS total_count,
                    (SELECT COUNT(oi.id)::int FROM orders.order_items oi WHERE oi.order_id = o.id) AS items_count,
                    (SELECT oi2.product_snapshot->>'avatar_url'
                     FROM orders.order_items oi2
                     WHERE oi2.order_id = o.id
                     ORDER BY oi2.id ASC LIMIT 1
                    ) AS preview_image,
                    COALESCE((
                        SELECT JSONB_AGG(item ORDER BY (item->>'line_total')::numeric DESC NULLS LAST)
                          FROM (
                              SELECT JSONB_BUILD_OBJECT(
                                   'name', oi3.product_snapshot->>'name',
                                   'quantity', oi3.quantity::text,
                                   'unit', oi3.product_snapshot->>'unit',
                                   'line_total', oi3.line_total::text
                              ) AS item
                              FROM orders.order_items oi3
                              WHERE oi3.order_id = o.id
                              ORDER BY oi3.line_total DESC NULLS LAST, oi3.id ASC
                              LIMIT 3
                          ) sub
                    ), '[]'::jsonb) AS top_items
                FROM orders.orders o
                JOIN ranked r ON r.id = o.id
                WHERE o.customer_id = $1
                  AND o.company_id = $2
                  AND o.id != $3
                  AND o.deleted_at IS NULL
                ORDER BY o.created_at DESC, o.id DESC
                LIMIT 5
                """,
                customer_id,
                company_id,
                order_id,
            ),
            self.pool.fetchrow(
                "SELECT id, name, logo_thumbnail FROM mydb.companies WHERE id = $1",
                company_id,
            ),
        )

        order["items"] = [dict(row) for row in item_rows]
        order["history"] = [dict(row) for row in history_rows]
        order["history_count"] = history_count or 0
        order["calls"] = [dict(row) for row in call_rows]
        order["calls_count"] = calls_count or 0
        order["item_changes"] = [dict(row) for row in item_change_rows]
        order["item_changes_count"] = item_changes_count or 0
        order["other_orders"] = [dict(row) for row in other_rows]
        order["other_orders_count"] = other_rows[0]["total_count"] if other_rows else 0
        order["company"] = dict(company_row) if company_row else None
        return order

    async def search_customer_orders(
        self,
        *,
        customer_id: int,
        company_id: int,
        exclude_order_id: int,
        q: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[dict], int]:
        """Поиск всех заказов того же клиента в той же компании.

        Если q передан — фильтрует через EXISTS на orders.order_items по
        product_snapshot->>'sku' и product_snapshot->>'name' (ILIKE %q%).
        """
        pattern = f"%{q}%" if q else None

        rows = await self.pool.fetch(
            """
            WITH ranked AS (
                SELECT id, ROW_NUMBER() OVER (
                    ORDER BY created_at ASC, id ASC
                ) AS seq
                FROM orders.orders
                WHERE customer_id = $1
                  AND company_id = $2
                  AND deleted_at IS NULL
            )
            SELECT
                o.id, o.company_order_number, o.status, o.created_at, o.total_amount,
                (SELECT COUNT(oi.id)::int
                   FROM orders.order_items oi
                  WHERE oi.order_id = o.id) AS items_count,
                (SELECT oi2.product_snapshot->>'avatar_url'
                   FROM orders.order_items oi2
                  WHERE oi2.order_id = o.id
                  ORDER BY oi2.id ASC LIMIT 1) AS preview_image,
                COALESCE((
                    SELECT JSONB_AGG(item ORDER BY (item->>'line_total')::numeric DESC NULLS LAST)
                      FROM (
                          SELECT JSONB_BUILD_OBJECT(
                               'name', oi3.product_snapshot->>'name',
                               'quantity', oi3.quantity::text,
                               'unit', oi3.product_snapshot->>'unit',
                               'line_total', oi3.line_total::text
                          ) AS item
                          FROM orders.order_items oi3
                          WHERE oi3.order_id = o.id
                          ORDER BY oi3.line_total DESC NULLS LAST, oi3.id ASC
                          LIMIT 3
                      ) sub
                ), '[]'::jsonb) AS top_items,
                r.seq::int AS sequence_number,
                CASE WHEN $4::text IS NULL THEN ARRAY[]::text[]
                ELSE (SELECT COALESCE(
                        ARRAY_AGG(DISTINCT oi4.product_snapshot->>'name')
                            FILTER (
                                WHERE oi4.product_snapshot->>'name' ILIKE $4
                                   OR oi4.product_snapshot->>'sku'  ILIKE $4
                            ),
                        ARRAY[]::text[]
                     )
                     FROM orders.order_items oi4
                     WHERE oi4.order_id = o.id)
                END AS matched_items
            FROM orders.orders o
            JOIN ranked r ON r.id = o.id
            WHERE o.customer_id = $1
              AND o.company_id = $2
              AND o.id != $3
              AND o.deleted_at IS NULL
              AND ($4::text IS NULL OR EXISTS (
                  SELECT 1 FROM orders.order_items oi
                   WHERE oi.order_id = o.id
                     AND (
                        oi.product_snapshot->>'sku'  ILIKE $4
                        OR oi.product_snapshot->>'name' ILIKE $4
                     )
              ))
            ORDER BY o.created_at DESC, o.id DESC
            LIMIT $5 OFFSET $6
            """,
            customer_id, company_id, exclude_order_id, pattern, limit, offset,
        )

        total = await self.pool.fetchval(
            """
            SELECT COUNT(*)::int
              FROM orders.orders o
             WHERE o.customer_id = $1
               AND o.company_id = $2
               AND o.id != $3
               AND o.deleted_at IS NULL
               AND ($4::text IS NULL OR EXISTS (
                   SELECT 1 FROM orders.order_items oi
                    WHERE oi.order_id = o.id
                      AND (
                         oi.product_snapshot->>'sku'  ILIKE $4
                         OR oi.product_snapshot->>'name' ILIKE $4
                      )
               ))
            """,
            customer_id, company_id, exclude_order_id, pattern,
        )

        result = []
        for row in rows:
            d = dict(row)
            matched = d.get("matched_items") or []
            d["matched_items"] = [m for m in matched if m][:3]
            result.append(d)
        return result, int(total or 0)

    async def create_company_order_call(
        self,
        *,
        order_id: int,
        company_id: int,
        company_user_id: int,
        result: str,
        callback_at,
        note: str | None,
        new_status: str | None,
        allowed_current_statuses: list[str] | None,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                current_status = await conn.fetchval(
                    """
                    SELECT status
                    FROM orders.orders
                    WHERE id = $1
                      AND company_id = $2
                      AND deleted_at IS NULL
                    FOR UPDATE
                    """,
                    order_id,
                    company_id,
                )
                if current_status is None:
                    return None
                if current_status == "new":
                    raise ValueError("Необходимо принять заказ перед записью звонка")
                if current_status in ("completed", "cancelled"):
                    raise ValueError("Заказ завершён, звонки больше не пишутся")
                if (
                    new_status is not None
                    and new_status != current_status
                    and allowed_current_statuses is not None
                    and current_status not in allowed_current_statuses
                ):
                    raise ValueError("Недопустимый переход статуса заказа")

                call = await conn.fetchrow(
                    """
                    INSERT INTO orders.order_calls
                        (order_id, company_user_id, called_at, result, callback_at, note)
                    VALUES ($1, $2, NOW(), $3, $4, $5)
                    RETURNING id, order_id, company_user_id, called_at, result,
                              callback_at, note, created_at
                    """,
                    order_id,
                    company_user_id,
                    result,
                    callback_at,
                    note,
                )

                # Обновляем запланированное время перезвона в самом заказе
                if result == "callback_requested":
                    await conn.execute(
                        "UPDATE orders.orders SET callback_scheduled_at = $1 WHERE id = $2",
                        callback_at,
                        order_id,
                    )
                elif result in ("confirmed", "cancelled"):
                    await conn.execute(
                        "UPDATE orders.orders SET callback_scheduled_at = NULL WHERE id = $1",
                        order_id,
                    )
                # no_answer: не трогаем callback_scheduled_at

                if new_status is not None and new_status != current_status:
                    await conn.execute(
                        """
                        UPDATE orders.orders
                           SET status = $4,
                               updated_at = NOW()
                         WHERE id = $1
                           AND company_id = $2
                           AND status = $3
                           AND deleted_at IS NULL
                        """,
                        order_id,
                        company_id,
                        current_status,
                        new_status,
                    )
                    await conn.execute(
                        """
                        INSERT INTO orders.order_status_history
                            (
                                order_id, from_status, to_status, changed_by_role,
                                changed_by_company_user_id, call_id
                            )
                        VALUES ($1, $2, $3, 'company', $4, $5)
                        """,
                        order_id,
                        current_status,
                        new_status,
                        company_user_id,
                        call["id"],
                    )

                return dict(call)

    async def accept_company_order(
        self,
        *,
        order_id: int,
        company_id: int,
        company_user_id: int,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    f"""
                    UPDATE orders.orders AS o
                       SET status = 'awaiting_call',
                           updated_at = NOW()
                     WHERE id = $1
                       AND company_id = $2
                       AND status = 'new'
                       AND deleted_at IS NULL
                 RETURNING id, company_order_number, customer_id, company_id, status, type, customer_name,
                           delivery_address, ST_AsText(delivery_geo::geometry) AS delivery_geo,
                           delivery_date,
                           phone, customer_comment, manager_comment, total_amount,
                           callback_scheduled_at, created_at, updated_at,
                           o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
                    """,
                    order_id,
                    company_id,
                )
                if not row:
                    return None
                await conn.execute(
                    """
                    INSERT INTO orders.order_status_history
                        (order_id, from_status, to_status, changed_by_role, changed_by_company_user_id)
                    VALUES ($1, 'new', 'awaiting_call', 'company', $2)
                    """,
                    order_id,
                    company_user_id,
                )
        return await self._hydrate_order_detail(dict(row))

    async def update_company_order_status(
        self,
        *,
        order_id: int,
        company_id: int,
        company_user_id: int,
        current_status: str,
        new_status: str,
        comment: str | None,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    f"""
                    UPDATE orders.orders AS o
                       SET status = $4::text,
                           callback_scheduled_at = CASE
                               WHEN $4::text IN ('awaiting_call', 'callback_scheduled') THEN callback_scheduled_at
                               ELSE NULL
                           END,
                           manager_comment = COALESCE($5, manager_comment),
                           updated_at = NOW()
                     WHERE id = $1
                       AND company_id = $2
                       AND status = $3
                       AND deleted_at IS NULL
                 RETURNING id, company_order_number, customer_id, company_id, status, type,
                           delivery_address, customer_name,
                           ST_AsText(delivery_geo::geometry) AS delivery_geo,
                           delivery_date,
                           phone, customer_comment, manager_comment, total_amount,
                           callback_scheduled_at, created_at, updated_at,
                           o.promo_code, {PROMO_DISCOUNT_SQL} AS promo_discount
                    """,
                    order_id,
                    company_id,
                    current_status,
                    new_status,
                    comment,
                )
                if not row:
                    return None

                history_row = await conn.fetchrow(
                    """
                    INSERT INTO orders.order_status_history
                        (
                            order_id, from_status, to_status, changed_by_role,
                            changed_by_company_user_id, comment
                        )
                    VALUES ($1, $2, $3, 'company', $4, $5)
                    RETURNING id, order_id, from_status, to_status, changed_by_role,
                              changed_by_company_user_id, changed_by_customer_id, comment, call_id, created_at
                    """,
                    order_id,
                    current_status,
                    new_status,
                    company_user_id,
                    comment,
                )
                return {"order": dict(row), "history_entry": dict(history_row)}

    @staticmethod
    async def _recalculate_total_amount(conn: asyncpg.Connection, order_id: int) -> None:
        await conn.execute(
            """
            UPDATE orders.orders
               SET total_amount = COALESCE(
                       (SELECT SUM(line_total)
                        FROM orders.order_items
                        WHERE order_id = $1),
                       0
                   ),
                   updated_at = NOW()
             WHERE id = $1
            """,
            order_id,
        )

    @staticmethod
    async def _lock_order_for_edit(
        conn: asyncpg.Connection,
        order_id: int,
        company_id: int,
        editable_statuses: list[str],
    ) -> str | None:
        """Берёт FOR UPDATE на заказ, проверяет редактируемость. Возвращает текущий статус."""
        status = await conn.fetchval(
            """
            SELECT status FROM orders.orders
            WHERE id = $1 AND company_id = $2 AND deleted_at IS NULL
            FOR UPDATE
            """,
            order_id,
            company_id,
        )
        if status is None:
            return None
        if status not in editable_statuses:
            raise ValueError(
                "Редактирование позиций недоступно для текущего статуса заказа"
            )
        return status

    async def update_company_order_item(
        self,
        *,
        order_id: int,
        item_id: int,
        company_id: int,
        company_user_id: int,
        quantity: Decimal,
        editable_statuses: list[str],
        comment: str | None = None,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                status = await self._lock_order_for_edit(
                    conn, order_id, company_id, editable_statuses
                )
                if status is None:
                    return None

                item = await conn.fetchrow(
                    """
                    SELECT id, product_id, quantity, unit_price, product_snapshot
                    FROM orders.order_items
                    WHERE id = $1 AND order_id = $2
                    FOR UPDATE
                    """,
                    item_id,
                    order_id,
                )
                if item is None:
                    return None

                # Остаток товара здесь не спрашивается вовсе: см. комментарий
                # к _snapshot_product выше.
                snapshot = item["product_snapshot"]
                product_name = snapshot.get("name") if isinstance(snapshot, dict) else None
                await self._log_item_change(
                    conn,
                    order_id=order_id,
                    change_type="item_quantity_changed",
                    product_id=item["product_id"],
                    product_name_snapshot=product_name,
                    old_quantity=item["quantity"],
                    new_quantity=quantity,
                    changed_by_company_user_id=company_user_id,
                    comment=comment,
                )

                unit_price = item["unit_price"]
                line_total = unit_price * quantity if unit_price is not None else None

                row = await conn.fetchrow(
                    """
                    UPDATE orders.order_items
                       SET quantity = $2,
                           line_total = $3
                     WHERE id = $1
                 RETURNING id, product_id, quantity, unit_price, line_total,
                           product_snapshot, created_at
                    """,
                    item_id,
                    quantity,
                    line_total,
                )

                await self._recalculate_total_amount(conn, order_id)
                return dict(row)

    async def delete_company_order_item(
        self,
        *,
        order_id: int,
        item_id: int,
        company_id: int,
        company_user_id: int,
        editable_statuses: list[str],
        comment: str | None = None,
    ) -> bool:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                status = await self._lock_order_for_edit(
                    conn, order_id, company_id, editable_statuses
                )
                if status is None:
                    return False

                item = await conn.fetchrow(
                    """
                    SELECT product_id, quantity, product_snapshot
                    FROM orders.order_items
                    WHERE id = $1 AND order_id = $2
                    FOR UPDATE
                    """,
                    item_id,
                    order_id,
                )
                if item is None:
                    return False

                remaining = await conn.fetchval(
                    "SELECT COUNT(*) FROM orders.order_items WHERE order_id = $1",
                    order_id,
                )
                if remaining <= 1:
                    raise ValueError("Нельзя удалить последнюю позицию заказа")

                snapshot = item["product_snapshot"]
                product_name = snapshot.get("name") if isinstance(snapshot, dict) else None
                await self._log_item_change(
                    conn,
                    order_id=order_id,
                    change_type="item_removed",
                    product_id=item["product_id"],
                    product_name_snapshot=product_name,
                    old_quantity=item["quantity"],
                    new_quantity=None,
                    changed_by_company_user_id=company_user_id,
                    comment=comment,
                )

                await conn.execute(
                    "DELETE FROM orders.order_items WHERE id = $1",
                    item_id,
                )
                await self._recalculate_total_amount(conn, order_id)
                return True

    async def add_company_order_item(
        self,
        *,
        order_id: int,
        product_id: int,
        quantity: Decimal,
        company_id: int,
        company_user_id: int,
        editable_statuses: list[str],
        comment: str | None = None,
    ) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                status = await self._lock_order_for_edit(
                    conn, order_id, company_id, editable_statuses
                )
                if status is None:
                    return None

                # Заказ должен быть у этой же компании, и товар тоже
                product = await conn.fetchrow(
                    """
                    SELECT p.id, pg.company_id, p.group_id, p.sku, p.name, p.price,
                           p.old_price, p.discount_percent, p.description, p.unit,
                           p.brand, p.about_product, p.equipment, p.warranty,
                           p.extra_info, p.quantity, image.avatar_url,
                           mydb.product_blago_promo(p.id, p.group_id, p.price, p.old_price) AS promo,
                           -- заказ заблокирован выше: код читается тем же запросом, без второго круга
                           (SELECT o.promo_code FROM orders.orders o WHERE o.id = $2) AS order_promo_code
                    FROM mydb.products p
                    JOIN mydb.productgroup pg ON pg.id = p.group_id
                    LEFT JOIN LATERAL (
                        SELECT COALESCE(pi.thumbnail_url, pi.image_url) AS avatar_url
                        FROM mydb.product_images pi
                        WHERE pi.product_id = p.id
                        ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
                        LIMIT 1
                    ) image ON true
                    WHERE p.id = $1
                      AND p.is_published = TRUE
                      AND p.deleted_at IS NULL
                      AND pg.deleted_at IS NULL
                    """,
                    product_id,
                    order_id,
                )
                if product is None:
                    raise ValueError(f"Товар недоступен: product_id={product_id}")
                if product["company_id"] != company_id:
                    raise ValueError("Товар принадлежит другой компании")

                # Остаток (product["quantity"]) добавлению не мешает: он
                # ознакомительный, см. комментарий к _snapshot_product выше.
                # Заказ, оформленный с кодом БЛАГО, и докинутая позиция идёт со скидкой —
                # если акция по ней действует сейчас; иначе по полной цене. Заказ без кода
                # скидку не получает никогда: покупатель её не заявлял.
                [line] = price_lines([product], {product["id"]: quantity}, product["order_promo_code"])
                unit_price = line.price
                line_total = unit_price * quantity if unit_price is not None else None
                snapshot = self._snapshot_product(product, line)

                row = await conn.fetchrow(
                    """
                    INSERT INTO orders.order_items
                        (order_id, product_id, quantity, unit_price, line_total, product_snapshot)
                    VALUES ($1, $2, $3, $4, $5, $6)
                    RETURNING id, product_id, quantity, unit_price, line_total,
                              product_snapshot, created_at
                    """,
                    order_id,
                    product_id,
                    quantity,
                    unit_price,
                    line_total,
                    snapshot,
                )

                await self._log_item_change(
                    conn,
                    order_id=order_id,
                    change_type="item_added",
                    product_id=product["id"],
                    product_name_snapshot=product["name"],
                    old_quantity=None,
                    new_quantity=quantity,
                    changed_by_company_user_id=company_user_id,
                    comment=comment,
                )

                await self._recalculate_total_amount(conn, order_id)
                return dict(row)
