"""Фоновые проходы ленты.

refresh_project_quality — полный пересчёт заполненности. Страховка от
пропущенного пути записи и единственный способ переписать всех при смене
QUALITY_VERSION. Раз в сутки; первый проход через две минуты после старта.

refresh_project_stats — показы/открытия за FEED_STATS_WINDOW_DAYS из сервиса
аналитики одним вызовом `top` по всем публичным проектам. Объекты, которых
аналитика не вернула, записываются нулями — иначе проект, у которого показы
были месяц назад, навсегда остался бы «тёплым» со старыми цифрами. Раз в час;
первый проход через минуту после старта, чтобы не бить в аналитику, пока она
сама поднимается (она деплоится раньше api-server, но `up --wait` — не гарантия
прогрева).

Ошибки обоих проходов цикл логирует и ждёт следующего интервала: лента живёт на
вчерашних цифрах, это не авария.

Оба прохода идут по двум типам объектов: проекты и товары, каждый в своём
try — отказ одного не отменяет другой. Для товаров список id режется пачками
(_STATS_CHUNK): отчёты аналитики не принимают больше 20 000 объектов за раз.

feed_catalog_loop — каталог ленты товаров в памяти процесса
(product_catalog.py), раз в FEED_PRODUCTS_CATALOG_TTL_SECONDS.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from app.clients import analytics as analytics_client
from app.config import settings
from app.repositories.feed import FeedRepository
from app.repositories.feed_products import ProductFeedRepository
from app.services.feed.product_catalog import catalog_cache
from app.services.feed.product_quality import product_quality
from app.services.feed.quality import project_quality
from app.utils.logging import get_logger

logger = get_logger("feed.loops")

_STATS_FIRST_DELAY_SECONDS = 60
# Позже показов, чтобы два прохода после деплоя не шли в базу одновременно.
_QUALITY_FIRST_DELAY_SECONDS = 120

# Отчёты аналитики требуют явный список объектов и не принимают больше
# MaxEntityIDs (20 000) за раз. Публичных товаров на проде 14 183 и будет
# больше, поэтому список режется пачками, а ответы склеиваются.
_STATS_CHUNK = 10_000


async def refresh_project_quality(pool) -> int:
    repo = FeedRepository(pool)
    written = 0
    for project_id, facts in await repo.list_all_project_facts():
        result = project_quality(facts)
        await repo.upsert_quality("project", project_id, result.score, result.breakdown, result.version)
        written += 1
    return written


async def refresh_project_stats(pool, today: date | None = None) -> int:
    repo = FeedRepository(pool)
    ids = await repo.list_public_project_ids()
    if not ids:
        return 0
    today = today or datetime.now(UTC).date()
    # -1: диапазон включительный (как в company_analytics.py), иначе окно
    # получается на день длиннее заявленных FEED_STATS_WINDOW_DAYS.
    date_from = today - timedelta(days=settings.FEED_STATS_WINDOW_DAYS - 1)
    items = await analytics_client.top(
        date_from=date_from.isoformat(),
        date_to=today.isoformat(),
        entity_type="project",
        entity_ids=ids,
        sort="card_impressions",
        limit=len(ids),
    )
    stats: dict[int, tuple[int, int]] = {i: (0, 0) for i in ids}
    for item in items:
        metrics = item.get("metrics") or {}
        entity_id = int(item["entity_id"])
        if entity_id in stats:
            stats[entity_id] = (int(metrics.get("card_impressions", 0)), int(metrics.get("views", 0)))
    rows = [(entity_id, imp, views, 0) for entity_id, (imp, views) in stats.items()]
    await repo.upsert_stats_many("project", rows)
    return len(rows)


async def refresh_product_quality(pool) -> int:
    """Полный проход по товарам. Страховка от пропущенного пути записи и
    единственный способ переписать всех при смене PRODUCT_QUALITY_VERSION."""
    repo = ProductFeedRepository(pool)
    written = 0
    for product_id, facts in await repo.list_all_product_facts():
        result = product_quality(facts)
        await repo.upsert_quality("product", product_id, result.score, result.breakdown, result.version)
        written += 1
    return written


async def refresh_company_product_quality(pool, company_id: int) -> int:
    """Пересчёт заполненности всех товаров одной компании — после импорта прайса.

    Пакетно, а не задачей на товар: finalize импорта обновляет до девятнадцати
    тысяч строк, и столько же fire-and-forget задач положили бы цикл событий.
    """
    repo = ProductFeedRepository(pool)
    written = 0
    for product_id, facts in await repo.list_company_product_facts(company_id):
        result = product_quality(facts)
        await repo.upsert_quality("product", product_id, result.score, result.breakdown, result.version)
        written += 1
    logger.info("Лента: заполненность пересчитана у %s товаров компании %s", written, company_id)
    return written


async def refresh_company_product_quality_logged(pool, company_id: int) -> None:
    """Обёртка для фоновой задачи импорта: ошибка пересчёта не должна вылетать из ASGI.
    Скрипт и тесты зовут refresh_company_product_quality напрямую — там исключение нужно.

    Следом обновляется каталог ленты: finalize импорта меняет тысячи строк
    разом, и ждать очередного интервала здесь незачем.
    """
    try:
        await refresh_company_product_quality(pool, company_id)
    except Exception as e:  # фоновая задача
        logger.warning("Лента: пересчёт заполненности товаров компании %s не удался: %s", company_id, e)
    try:
        await catalog_cache.refresh(ProductFeedRepository(pool))
    except Exception as e:  # фоновая задача
        logger.warning("Лента: обновление каталога товаров после импорта компании %s не удалось: %s",
                       company_id, e)


async def refresh_product_stats(pool, today: date | None = None) -> int:
    """Показы, открытия и корзина за окно из аналитики — пачками по _STATS_CHUNK.

    Корзина приезжает тем же ответом (`add_to_cart` в отчёте top), поэтому
    вторая ставка воронки не требует ни одного дополнительного запроса.
    """
    repo = ProductFeedRepository(pool)
    ids = await repo.list_public_product_ids()
    if not ids:
        return 0
    today = today or datetime.now(UTC).date()
    date_from = today - timedelta(days=settings.FEED_STATS_WINDOW_DAYS - 1)
    stats: dict[int, tuple[int, int, int]] = {i: (0, 0, 0) for i in ids}
    for start in range(0, len(ids), _STATS_CHUNK):
        chunk = ids[start:start + _STATS_CHUNK]
        items = await analytics_client.top(
            date_from=date_from.isoformat(),
            date_to=today.isoformat(),
            entity_type="product",
            entity_ids=chunk,
            sort="card_impressions",
            limit=len(chunk),
        )
        for item in items:
            metrics = item.get("metrics") or {}
            entity_id = int(item["entity_id"])
            if entity_id in stats:
                # Действия приезжают картой в metrics.actions, как их читает
                # company_analytics.py — плоского add_to_cart в metrics нет.
                actions = metrics.get("actions") or {}
                stats[entity_id] = (
                    int(metrics.get("card_impressions", 0)),
                    int(metrics.get("views", 0)),
                    int(actions.get("add_to_cart", 0)),
                )
    rows = [(entity_id, imp, views, cart) for entity_id, (imp, views, cart) in stats.items()]
    await repo.upsert_stats_many("product", rows)
    return len(rows)


async def feed_quality_loop(pool) -> None:
    # Первый проход вскоре после старта, а не через сутки: таймер сбрасывается
    # каждым деплоем, и при деплоях чаще раза в сутки проход не наступал
    # никогда — на проде quality_score был нулём у всех товаров и проектов.
    await asyncio.sleep(_QUALITY_FIRST_DELAY_SECONDS)
    while True:
        for label, pass_ in (("проектов", refresh_project_quality), ("товаров", refresh_product_quality)):
            try:
                logger.info("Лента: заполненность пересчитана у %s %s", await pass_(pool), label)
            except Exception as e:  # фоновый цикл
                logger.warning("Лента: пересчёт заполненности (%s) не удался: %s", label, e)
        await asyncio.sleep(settings.FEED_QUALITY_INTERVAL_SECONDS)


async def feed_catalog_loop(pool) -> None:
    """Каталог ленты товаров в памяти: первая сборка сразу при старте (до неё
    первая страница собрала бы его сама, дождавшись базы), дальше по TTL.
    Неудача оставляет прежний каталог — лента живёт на нём до следующего раза."""
    repo = ProductFeedRepository(pool)
    while True:
        try:
            catalog = await catalog_cache.refresh(repo)
            logger.info("Лента: каталог товаров обновлён, %s товаров", len(catalog.products))
        except Exception as e:  # фоновый цикл
            logger.warning("Лента: обновление каталога товаров не удалось: %s", e)
        await asyncio.sleep(settings.FEED_PRODUCTS_CATALOG_TTL_SECONDS)


async def feed_stats_loop(pool) -> None:
    await asyncio.sleep(_STATS_FIRST_DELAY_SECONDS)
    while True:
        for label, pass_ in (("проектов", refresh_project_stats), ("товаров", refresh_product_stats)):
            try:
                logger.info("Лента: показы обновлены у %s %s", await pass_(pool), label)
            except Exception as e:  # фоновый цикл
                logger.warning("Лента: обновление показов (%s) не удалось: %s", label, e)
        await asyncio.sleep(settings.FEED_STATS_INTERVAL_SECONDS)
