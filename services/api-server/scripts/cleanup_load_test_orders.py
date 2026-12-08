"""Удаление заказов, созданных нагрузочным тестом (X-Load-Test / orders.orders.is_load_test).

Просто DELETE по флагу делать нельзя: чекаут по-настоящему списывает остаток
товара (`OrdersRepository._decrement_stock`), и без возврата остатка склад
навсегда занизился бы на количество из тестовых заказов. Поэтому скрипт сперва
возвращает остаток по каждому такому заказу (та же логика, что у
`_restore_stock`/отмены заказа), и только потом удаляет строки — `order_items`
и `order_status_history` уходят каскадом (`ON DELETE CASCADE`, миграция 074).

Использование:
    uv run python -m scripts.cleanup_load_test_orders            # dry-run
    uv run python -m scripts.cleanup_load_test_orders --apply
"""
import argparse
import asyncio

import asyncpg

from app.config import settings


async def _cleanup(conn: asyncpg.Connection, *, apply: bool) -> None:
    orders = await conn.fetch(
        """
        SELECT id, company_id, total_amount
        FROM orders.orders
        WHERE is_load_test
        ORDER BY id
        """
    )
    if not orders:
        print("Тестовых заказов не найдено — чистить нечего.")
        return

    print(f"Найдено тестовых заказов: {len(orders)}")
    for order in orders:
        print(
            f"  order_id={order['id']} company_id={order['company_id']} "
            f"total={order['total_amount']}"
        )

    if not apply:
        print("\nDRY-RUN: ничего не удалено. Повторите с --apply.")
        return

    async with conn.transaction():
        # Возврат остатка — ДО удаления: после DELETE order_items их уже не с
        # чем сопоставить с order_id.
        restored = await conn.execute(
            """
            UPDATE mydb.products p
               SET quantity = p.quantity + oi.quantity
              FROM orders.order_items oi
              JOIN orders.orders o ON o.id = oi.order_id
             WHERE o.is_load_test
               AND oi.product_id = p.id
               AND p.quantity IS NOT NULL
            """
        )
        deleted = await conn.execute(
            "DELETE FROM orders.orders WHERE is_load_test"
        )
        print(f"\nОстаток товара восстановлен: {restored}")
        print(f"Удалено заказов: {deleted}")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Применить удаление (по умолчанию — dry-run)"
    )
    args = parser.parse_args()

    conn = await asyncpg.connect(settings.database_dsn)
    try:
        await _cleanup(conn, apply=args.apply)
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
