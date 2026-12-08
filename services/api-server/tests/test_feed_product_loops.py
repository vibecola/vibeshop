"""Проходы по товарам: пакетный пересчёт, пачки id в аналитику, обнуление пропавших."""
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.feed_products import ProductFacts
from app.services.feed import loops

FACTS = ProductFacts(description_len=600, image_count=5, attribute_count=5, has_brand=True,
                     about_len=300, equipment_len=40, warranty_len=40, extra_info_len=0, has_price=True)


def pool_mock():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchrow = AsyncMock(return_value=None)
    pool.execute = AsyncMock()
    pool.executemany = AsyncMock()
    return pool


@pytest.mark.asyncio
async def test_full_quality_pass_writes_every_product():
    with patch.object(loops, "ProductFeedRepository") as cls:
        repo = cls.return_value
        repo.list_all_product_facts = AsyncMock(return_value=[(1, FACTS), (2, FACTS)])
        repo.upsert_quality = AsyncMock()
        assert await loops.refresh_product_quality(pool_mock()) == 2
        assert repo.upsert_quality.await_count == 2
        assert repo.upsert_quality.await_args.args[0] == "product"
        assert repo.upsert_quality.await_args.args[2] == 100.0


@pytest.mark.asyncio
async def test_company_pass_is_scoped_and_does_not_walk_the_catalog():
    with patch.object(loops, "ProductFeedRepository") as cls:
        repo = cls.return_value
        repo.list_company_product_facts = AsyncMock(return_value=[(1, FACTS)])
        repo.list_all_product_facts = AsyncMock()
        repo.upsert_quality = AsyncMock()
        assert await loops.refresh_company_product_quality(pool_mock(), 9) == 1
        repo.list_company_product_facts.assert_awaited_once_with(9)
        repo.list_all_product_facts.assert_not_awaited()


@pytest.mark.asyncio
async def test_logged_company_pass_swallows_the_error_and_names_the_company():
    """Фоновая задача импорта: ошибка БД не должна вылетать из ASGI трейсбеком."""
    with patch.object(loops, "refresh_company_product_quality",
                      AsyncMock(side_effect=RuntimeError("connection reset"))), \
         patch.object(loops, "logger") as logger:
        await loops.refresh_company_product_quality_logged(pool_mock(), 9)
    logger.warning.assert_called_once()
    args = logger.warning.call_args.args
    assert 9 in args and "connection reset" in str(args[-1])


@pytest.mark.asyncio
async def test_logged_company_pass_runs_the_real_pass():
    with patch.object(loops, "refresh_company_product_quality", AsyncMock(return_value=3)) as real:
        pool = pool_mock()
        await loops.refresh_company_product_quality_logged(pool, 9)
    real.assert_awaited_once_with(pool, 9)


@pytest.mark.asyncio
async def test_stats_are_requested_in_chunks_under_the_analytics_ceiling():
    """Отчёты аналитики не принимают больше MaxEntityIDs (20 000) за раз."""
    ids = list(range(1, 25_001))
    with patch.object(loops, "ProductFeedRepository") as cls, \
         patch.object(loops.analytics_client, "top", AsyncMock(return_value=[])) as top:
        repo = cls.return_value
        repo.list_public_product_ids = AsyncMock(return_value=ids)
        repo.upsert_stats_many = AsyncMock()
        written = await loops.refresh_product_stats(pool_mock(), today=date(2026, 9, 10))
    assert written == 25_000
    assert top.await_count == 3
    assert all(len(call.kwargs["entity_ids"]) <= loops._STATS_CHUNK for call in top.await_args_list)
    assert all(call.kwargs["entity_type"] == "product" for call in top.await_args_list)


@pytest.mark.asyncio
async def test_stats_take_cart_from_the_same_answer_and_zero_the_missing():
    answer = [{"entity_id": 1, "metrics": {"card_impressions": 100, "views": 10, "actions": {"add_to_cart": 3}}}]
    with patch.object(loops, "ProductFeedRepository") as cls, \
         patch.object(loops.analytics_client, "top", AsyncMock(return_value=answer)):
        repo = cls.return_value
        repo.list_public_product_ids = AsyncMock(return_value=[1, 2])
        repo.upsert_stats_many = AsyncMock()
        await loops.refresh_product_stats(pool_mock(), today=date(2026, 9, 10))
    rows = dict((r[0], r[1:]) for r in repo.upsert_stats_many.await_args.args[1])
    assert rows[1] == (100, 10, 3)
    # Товар, которого аналитика не вернула, обнуляется: иначе он навсегда
    # остался бы «тёплым» с прошлогодними цифрами.
    assert rows[2] == (0, 0, 0)


@pytest.mark.asyncio
async def test_quality_loop_runs_both_entity_types_even_if_one_fails():
    with patch.object(loops, "refresh_project_quality", AsyncMock(side_effect=RuntimeError("бум"))), \
         patch.object(loops, "refresh_product_quality", AsyncMock(return_value=7)) as products, \
         patch.object(loops.asyncio, "sleep", AsyncMock(side_effect=[None, StopAsyncIteration])):
        with pytest.raises(StopAsyncIteration):
            await loops.feed_quality_loop(pool_mock())
    products.assert_awaited()


@pytest.mark.asyncio
async def test_catalog_loop_refreshes_at_start_and_then_every_ttl():
    with patch.object(loops, "catalog_cache") as cache, \
         patch.object(loops.asyncio, "sleep", AsyncMock(side_effect=[StopAsyncIteration])) as sleep:
        cache.refresh = AsyncMock(return_value=MagicMock(products=(1, 2)))
        with pytest.raises(StopAsyncIteration):
            await loops.feed_catalog_loop(pool_mock())
    # Первая сборка до первой паузы: иначе первая страница после деплоя ждала бы базу сама.
    cache.refresh.assert_awaited_once()
    assert sleep.await_args.args[0] == loops.settings.FEED_PRODUCTS_CATALOG_TTL_SECONDS


@pytest.mark.asyncio
async def test_catalog_loop_survives_a_failed_refresh():
    with patch.object(loops, "catalog_cache") as cache, \
         patch.object(loops.asyncio, "sleep", AsyncMock(side_effect=[None, StopAsyncIteration])):
        cache.refresh = AsyncMock(side_effect=[RuntimeError("база"), MagicMock(products=())])
        with pytest.raises(StopAsyncIteration):
            await loops.feed_catalog_loop(pool_mock())
    assert cache.refresh.await_count == 2


@pytest.mark.asyncio
async def test_company_quality_pass_refreshes_the_catalog_right_away():
    """finalize импорта меняет тысячи строк разом — ждать интервала незачем."""
    with patch.object(loops, "refresh_company_product_quality", AsyncMock(return_value=3)), \
         patch.object(loops, "catalog_cache") as cache:
        cache.refresh = AsyncMock()
        await loops.refresh_company_product_quality_logged(pool_mock(), 9)
    cache.refresh.assert_awaited_once()


@pytest.mark.asyncio
async def test_quality_loop_first_pass_comes_soon_after_start_not_a_day_later():
    """Таймер сбрасывается каждым деплоем: цикл, который сначала спал сутки, при
    деплоях чаще раза в сутки не доходил до прохода ни разу — на проде
    quality_score был нулём у всех товаров и проектов."""
    with patch.object(loops, "refresh_project_quality", AsyncMock(return_value=1)), \
         patch.object(loops, "refresh_product_quality", AsyncMock(return_value=1)) as products, \
         patch.object(loops.asyncio, "sleep", AsyncMock(side_effect=[None, StopAsyncIteration])) as sleep:
        with pytest.raises(StopAsyncIteration):
            await loops.feed_quality_loop(pool_mock())
    delays = [call.args[0] for call in sleep.await_args_list]
    assert delays[0] == loops._QUALITY_FIRST_DELAY_SECONDS
    assert delays[0] < loops.settings.FEED_QUALITY_INTERVAL_SECONDS
    # Проход случился между короткой паузой и суточной.
    assert delays[1] == loops.settings.FEED_QUALITY_INTERVAL_SECONDS
    products.assert_awaited_once()
