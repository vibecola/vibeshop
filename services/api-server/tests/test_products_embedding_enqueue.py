"""Task 10: attach фото товара кладёт job визуального эмбеддинга в Redis Stream.

Юнит-тесты на моках (без БД): проверяем, что каждый insert-путь product_images
зовёт enqueue_embed_job с id вернувшейся строки, и что контракт XADD верный.
"""
import pytest
from unittest.mock import AsyncMock, patch

from app import embed_enqueue
from app.embed_enqueue import EMBED_STREAM
from app.models import ProductImageCreate
from app.repositories.products import ProductRepository


@pytest.mark.asyncio
async def test_create_image_enqueues_embed_job():
    pool = AsyncMock()
    pool.fetchval = AsyncMock(return_value=777)
    repo = ProductRepository(pool)
    img = ProductImageCreate(product_id=1, image_url="http://x/y.jpg")

    with patch(
        "app.repositories.products.enqueue_embed_job", new_callable=AsyncMock
    ) as enq:
        result = await repo.create_image(img)

    assert result == 777
    enq.assert_awaited_once_with(777)


@pytest.mark.asyncio
async def test_attach_images_enqueues_each_image():
    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=None)  # company_id check пропущен (None)
    conn.fetch = AsyncMock(side_effect=[
        [],                            # текущее состояние (пусто → набор отличается → перезапись)
        [{"id": 10}, {"id": 11}],      # RETURNING id от INSERT
    ])
    repo = ProductRepository(AsyncMock())

    with patch(
        "app.repositories.products.enqueue_embed_job", new_callable=AsyncMock
    ) as enq:
        await repo.attach_images(
            conn, product_id=1, image_urls=["a.jpg", "b.jpg"], publish=False
        )

    assert [c.args[0] for c in enq.await_args_list] == [10, 11]


@pytest.mark.asyncio
async def test_enqueue_embed_job_xadd_contract():
    fake = AsyncMock()
    with patch.object(embed_enqueue, "_client", return_value=fake):
        await embed_enqueue.enqueue_embed_job(777)
    fake.xadd.assert_awaited_once_with(EMBED_STREAM, {"image_id": "777"})
