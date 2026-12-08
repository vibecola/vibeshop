"""Task 11: репозиторий/сервис фото-поиска (pgvector).

Стиль как в остальных тестах репо — мок пула (без реального Postgres). Проверяем
контракт запроса (SQL-параметры, литерал вектора, дедуп-маппинг) и оркестрацию
сервиса. Реальное поведение DISTINCT ON / фильтров видимости проверяется на живом
pgvector в сквозной проверке (Task 12).
"""
import io

import pytest
from unittest.mock import AsyncMock, patch
from PIL import Image

from fastapi import HTTPException

from app.repositories.visual_search import (
    FIND_SIMILAR_SQL,
    VisualSearchRepository,
    _vec_literal,
)
from app.services.visual_search import VisualSearchService, crop_image


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_vec_literal_format():
    assert _vec_literal([0.1, -0.5, 0.25]) == "[0.1,-0.5,0.25]"


@pytest.mark.asyncio
async def test_find_similar_passes_params_and_maps_rows():
    pool = AsyncMock()
    pool.fetch = AsyncMock(
        return_value=[
            {"product_id": 5, "distance": 0.1,
             "image_url": "u5.jpg", "thumbnail_url": "t5.jpg"},
            {"product_id": 9, "distance": 0.3,
             "image_url": "u9.jpg", "thumbnail_url": None},
        ]
    )
    repo = VisualSearchRepository(pool)

    out = await repo.find_similar([0.1, 0.2], company_id=42, k=7)

    assert out == [
        {"product_id": 5, "distance": 0.1,
         "image_url": "u5.jpg", "thumbnail_url": "t5.jpg"},
        {"product_id": 9, "distance": 0.3,
         "image_url": "u9.jpg", "thumbnail_url": None},
    ]
    args = pool.fetch.await_args.args
    assert args[0] is FIND_SIMILAR_SQL
    assert args[1] == "[0.1,0.2]"   # текстовый литерал вектора ($1::vector)
    assert args[2] == 42            # company_id
    assert args[3] == 7             # k


@pytest.mark.asyncio
async def test_find_similar_global_passes_none_company():
    """company_id=None -> в SQL уходит NULL, фильтр компании отключён (поиск по всем)."""
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[])
    repo = VisualSearchRepository(pool)

    await repo.find_similar([0.1, 0.2], company_id=None, k=5)

    args = pool.fetch.await_args.args
    assert args[2] is None   # company_id -> NULL ($2::int IS NULL OR ...)
    assert args[3] == 5


@pytest.mark.asyncio
async def test_service_embeds_then_queries():
    repo = AsyncMock()
    repo.find_similar = AsyncMock(return_value=[{"product_id": 5, "distance": 0.1}])
    service = VisualSearchService(repo)

    with patch(
        "app.services.visual_search.visual_search_client.embed_image",
        new_callable=AsyncMock,
        return_value=[0.1, 0.2],
    ) as emb:
        out = await service.search_by_photo(b"jpegbytes", company_id=42, k=7)

    emb.assert_awaited_once_with(b"jpegbytes")
    repo.find_similar.assert_awaited_once_with([0.1, 0.2], 42, 7)
    assert out == [{"product_id": 5, "distance": 0.1}]


def test_crop_image_crops_region():
    # доли 0..1 на фото 100x80: x=0.1->10px, y=0.25->20px, w=0.4->40px, h=0.375->30px
    out = crop_image(_png(100, 80), (0.1, 0.25, 0.4, 0.375))
    assert Image.open(io.BytesIO(out)).size == (40, 30)


def test_crop_image_clamps_out_of_bounds():
    # Рамка вылезает за правый/нижний край -> клампится в границы (100x80).
    # x=0.9->90px, w=0.5->вышло бы 140px, клампится к 100 => ширина 10; y=0.9->72px, h=0.5 => 8.
    out = crop_image(_png(100, 80), (0.9, 0.9, 0.5, 0.5))
    assert Image.open(io.BytesIO(out)).size == (10, 8)


def test_crop_image_fully_outside_raises():
    with pytest.raises(ValueError):
        crop_image(_png(100, 80), (2.0, 2.0, 0.2, 0.2))


@pytest.mark.asyncio
async def test_service_crops_before_embed():
    """crop задан -> на embed уходят обрезанные байты нужного размера."""
    repo = AsyncMock()
    repo.find_similar = AsyncMock(return_value=[])
    service = VisualSearchService(repo)

    with patch(
        "app.services.visual_search.visual_search_client.embed_image",
        new_callable=AsyncMock,
        return_value=[0.1],
    ) as emb:
        # 100x80: x=0.1->10, y=0.125->10, w=0.5->50, h=0.5->40
        await service.search_by_photo(_png(100, 80), company_id=None, k=3, crop=(0.1, 0.125, 0.5, 0.5))

    sent_bytes = emb.await_args.args[0]
    assert Image.open(io.BytesIO(sent_bytes)).size == (50, 40)


@pytest.mark.asyncio
async def test_service_bad_crop_raises_400():
    service = VisualSearchService(AsyncMock())
    with pytest.raises(HTTPException) as ei:
        await service.search_by_photo(_png(100, 80), company_id=None, k=3, crop=(5.0, 5.0, 0.1, 0.1))
    assert ei.value.status_code == 400
