"""Ручной запуск проходов ленты: заполненность и показы/открытия/корзина.

    uv run python -m scripts.feed_recompute                   # всё
    uv run python -m scripts.feed_recompute --quality         # только заполненность
    uv run python -m scripts.feed_recompute --stats           # только аналитика
    uv run python -m scripts.feed_recompute --products        # только товары
    uv run python -m scripts.feed_recompute --projects        # только проекты

Нужен после деплоя, чтобы не ждать суточного цикла, и после смены версии
формулы заполненности. Подключается тем же пулом, что приложение (connect_db),
и тем же клиентом аналитики (ANALYTICS_BASE_URL).
"""
from __future__ import annotations

import argparse
import asyncio

from app.clients import analytics as analytics_client
from app.database import connect_db
from app.services.feed.loops import (
    refresh_product_quality,
    refresh_product_stats,
    refresh_project_quality,
    refresh_project_stats,
)


async def run(*, quality: bool, stats: bool, projects: bool, products: bool) -> None:
    pool = await connect_db()
    try:
        if quality and projects:
            print(f"Заполненность проектов: {await refresh_project_quality(pool)}")
        if quality and products:
            print(f"Заполненность товаров: {await refresh_product_quality(pool)}")
        if stats:
            await analytics_client.init_client()
            try:
                if projects:
                    print(f"Показы проектов: {await refresh_project_stats(pool)}")
                if products:
                    print(f"Показы товаров: {await refresh_product_stats(pool)}")
            finally:
                await analytics_client.close_client()
    finally:
        await pool.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quality", action="store_true", help="только заполненность")
    ap.add_argument("--stats", action="store_true", help="только показы/открытия/корзина")
    ap.add_argument("--projects", action="store_true", help="только проекты")
    ap.add_argument("--products", action="store_true", help="только товары")
    a = ap.parse_args()
    both_passes = not a.quality and not a.stats
    both_types = not a.projects and not a.products
    asyncio.run(run(
        quality=both_passes or a.quality,
        stats=both_passes or a.stats,
        projects=both_types or a.projects,
        products=both_types or a.products,
    ))
