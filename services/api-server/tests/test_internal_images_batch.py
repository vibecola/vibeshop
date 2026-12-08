"""Tests for POST /internal/import/products/images-batch"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


async def mock_connect_db():
    return mock_pool


with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis

mock_redis = MagicMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()

# Берём токен из settings, а не из os.environ: settings создаётся один раз
# при первом импорте app, а другие тестовые модули (test_attributes,
# test_products, test_product_groups) при импорте перезаписывают
# os.environ["ADMIN_TOKEN"]. Из-за этого в полном прогоне заголовок
# расходился с тем, что проверяет роутер, и все запросы падали в 403.
from app.config import settings

ADMIN_TOKEN = settings.ADMIN_TOKEN
URL = "/internal/import/products/images-batch"


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


def _headers():
    return {"X-Admin-Token": ADMIN_TOKEN}


def test_no_token_returns_403(client):
    resp = client.post(
        URL,
        json={"company_id": 1, "images": [{"product_id": 1, "image_urls": ["https://x.com/a.jpg"], "publish": True}]},
    )
    assert resp.status_code == 403


@patch("app.services.import_products.ProductImportService.attach_images_batch", new_callable=AsyncMock)
def test_attach_images_called(mock_attach, client):
    mock_attach.return_value = None
    resp = client.post(
        URL,
        headers=_headers(),
        json={
            "company_id": 1,
            "images": [{"product_id": 42, "image_urls": ["https://example.com/a.jpg"], "publish": True}],
        },
    )
    assert resp.status_code == 200
    assert resp.json()["processed"] == 1
    mock_attach.assert_called_once()


@patch("app.services.import_products.ProductImportService.attach_images_batch", new_callable=AsyncMock)
def test_publish_false_passes_through(mock_attach, client):
    mock_attach.return_value = None
    resp = client.post(
        URL,
        headers=_headers(),
        json={
            "company_id": 1,
            "images": [{"product_id": 10, "image_urls": ["https://example.com/b.jpg"], "publish": False}],
        },
    )
    assert resp.status_code == 200
    call_images = mock_attach.call_args[0][1]
    assert call_images[0]["publish"] is False


@pytest.mark.asyncio
async def test_service_attach_images_calls_repo():
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo = MagicMock(spec=ProductRepository)
    repo.pool = MagicMock()

    mock_conn = AsyncMock()
    mock_conn.transaction = MagicMock(
        return_value=AsyncMock(
            __aenter__=AsyncMock(return_value=None),
            __aexit__=AsyncMock(return_value=None),
        )
    )
    acquire_ctx = MagicMock()
    acquire_ctx.__aenter__ = AsyncMock(return_value=mock_conn)
    acquire_ctx.__aexit__ = AsyncMock(return_value=None)
    repo.pool.acquire = MagicMock(return_value=acquire_ctx)
    repo.attach_images = AsyncMock()
    repo.get_publish_readiness = AsyncMock(return_value={
        "exists": True,
        "image_count": 1,
        "missing_axis_attrs": [],
        "price": 10,
        "company_id": 1,
        "group_deleted_at": None,
        "group_is_active": True,
    })
    repo.mark_product_published = AsyncMock()

    service = ProductImportService(repo)
    await service.attach_images_batch(
        company_id=1,
        images=[{"product_id": 42, "image_urls": ["https://x.com/a.jpg"], "publish": True}],
    )
    repo.attach_images.assert_called_once_with(
        mock_conn, 42, ["https://x.com/a.jpg"], False, company_id=1, thumbnail_urls=None,
        source_urls=None,
    )
    repo.mark_product_published.assert_awaited_once_with(mock_conn, 42)


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_skips_rewrite_when_unchanged(mock_enqueue):
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)  # owner == company_id
    conn.fetch = AsyncMock(return_value=[
        {"id": 1, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None},
        {"id": 2, "image_url": "https://s3/x/bbb.jpg", "thumbnail_url": None},
    ])
    conn.execute = AsyncMock()

    repo = ProductRepository(MagicMock())
    await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/bbb.jpg"], False, company_id=7,
    )
    conn.execute.assert_not_called()   # ни DELETE, ни INSERT
    mock_enqueue.assert_not_called()   # набор не изменился — не пере-эмбеддим


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_rewrites_when_set_differs(mock_enqueue):
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(side_effect=[
        [{"id": 1, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None}],  # текущее
        [{"id": 1}, {"id": 2}],                           # RETURNING id от INSERT
    ])
    conn.execute = AsyncMock()

    repo = ProductRepository(MagicMock())
    await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/ccc.jpg"], False, company_id=7,
    )
    conn.execute.assert_awaited()      # был DELETE
    mock_enqueue.assert_awaited()      # набор изменился — пере-эмбеддим


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_writes_thumbnails_on_insert(mock_enqueue):
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(side_effect=[[], [{"id": 1}, {"id": 2}]])
    conn.execute = AsyncMock()

    repo = ProductRepository(MagicMock())
    await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/bbb.jpg"], False, company_id=7,
        thumbnail_urls=["https://s3/x/aaa_thumb512.webp", None],
    )

    insert_args = conn.fetch.await_args_list[-1].args
    assert "thumbnail_url" in insert_args[0]
    assert insert_args[3] == ["https://s3/x/aaa_thumb512.webp", None]


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_backfills_thumbnail_without_rewrite(mock_enqueue):
    """Набор фото тот же, но превью в БД ещё NULL — дописываем его точечно."""
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(return_value=[
        {"id": 1, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None},
        {"id": 2, "image_url": "https://s3/x/bbb.jpg", "thumbnail_url": "https://s3/x/bbb_thumb512.webp"},
    ])
    conn.execute = AsyncMock()
    conn.executemany = AsyncMock()

    repo = ProductRepository(MagicMock())
    await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/bbb.jpg"], False, company_id=7,
        thumbnail_urls=["https://s3/x/aaa_thumb512.webp", "https://s3/x/bbb_thumb512.webp"],
    )

    conn.execute.assert_not_called()   # ни DELETE, ни INSERT
    mock_enqueue.assert_not_called()   # эмбеддинги не трогаем
    conn.executemany.assert_awaited_once()
    assert conn.executemany.await_args.args[1] == [(1, "https://s3/x/aaa_thumb512.webp")]


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_writes_source_urls_on_insert(mock_enqueue):
    """Адрес поставщика ложится рядом с фото: по нему импорт узнаёт прежний набор."""
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(side_effect=[[], [{"id": 1}, {"id": 2}]])
    conn.execute = AsyncMock()

    repo = ProductRepository(MagicMock())
    await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/bbb.jpg"], False, company_id=7,
        source_urls=["https://shop/a.jpg", "https://shop/b.jpg"],
    )

    insert_args = conn.fetch.await_args_list[-1].args
    assert "source_url" in insert_args[0]
    assert insert_args[4] == ["https://shop/a.jpg", "https://shop/b.jpg"]


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_backfills_source_url_without_rewrite(mock_enqueue):
    """Фото, прикреплённые до миграции 192: набор тот же, адрес поставщика
    дописывается точечно — иначе первый прогон после выката ничего бы не
    запомнил, и каталог перекачивался бы дальше."""
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(return_value=[
        {"id": 1, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None, "source_url": None},
        {"id": 2, "image_url": "https://s3/x/bbb.jpg", "thumbnail_url": None,
         "source_url": "https://shop/b.jpg"},
    ])
    conn.execute = AsyncMock()
    conn.executemany = AsyncMock()

    repo = ProductRepository(MagicMock())
    replaced = await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/bbb.jpg"], False, company_id=7,
        source_urls=["https://shop/a.jpg", "https://shop/b.jpg"],
    )

    assert replaced is False
    conn.execute.assert_not_called()
    mock_enqueue.assert_not_called()
    conn.executemany.assert_awaited_once()
    assert "source_url" in conn.executemany.await_args.args[0]
    assert conn.executemany.await_args.args[1] == [(1, "https://shop/a.jpg")]


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_reorders_same_files_without_rewrite(mock_enqueue):
    """Поставщик переставил те же фото местами: меняется только порядок строк.

    Удаление и вставка заново пересчитывали бы эмбеддинги, а visual-search
    ради этого качает оригинал из бакета — у одного поставщика так уходили
    десятки тысяч скачиваний в день при неизменных файлах."""
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(return_value=[
        {"id": 1, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None,
         "source_url": "https://shop/a.jpg", "sort_order": 1},
        {"id": 2, "image_url": "https://s3/x/bbb.jpg", "thumbnail_url": None,
         "source_url": "https://shop/b.jpg", "sort_order": 2},
        {"id": 3, "image_url": "https://s3/x/ccc.jpg", "thumbnail_url": None,
         "source_url": "https://shop/c.jpg", "sort_order": 3},
    ])
    conn.execute = AsyncMock()
    conn.executemany = AsyncMock()

    repo = ProductRepository(MagicMock())
    changed = await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/ccc.jpg", "https://s3/x/bbb.jpg"],
        False, company_id=7,
        source_urls=["https://shop/a.jpg", "https://shop/c.jpg", "https://shop/b.jpg"],
    )

    assert changed is True             # порядок в карточке и в поиске другой
    conn.execute.assert_not_called()   # ни DELETE, ни INSERT
    mock_enqueue.assert_not_called()   # файлы те же — эмбеддинги не трогаем
    conn.executemany.assert_awaited_once()   # адреса поставщика переехали вместе со строками
    assert "sort_order" in conn.executemany.await_args.args[0]
    assert conn.executemany.await_args.args[1] == [(3, 2), (2, 3)]


@pytest.mark.asyncio
@patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock)
async def test_attach_images_reorders_a_set_with_a_repeated_file(mock_enqueue):
    """Один файл дважды в наборе: каждой позиции достаётся своя строка."""
    from app.repositories.products import ProductRepository

    conn = AsyncMock()
    conn.fetchval = AsyncMock(return_value=7)
    conn.fetch = AsyncMock(return_value=[
        {"id": 1, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None, "sort_order": 1},
        {"id": 2, "image_url": "https://s3/x/bbb.jpg", "thumbnail_url": None, "sort_order": 2},
        {"id": 3, "image_url": "https://s3/x/aaa.jpg", "thumbnail_url": None, "sort_order": 3},
    ])
    conn.execute = AsyncMock()
    conn.executemany = AsyncMock()

    repo = ProductRepository(MagicMock())
    await repo.attach_images(
        conn, 42, ["https://s3/x/aaa.jpg", "https://s3/x/aaa.jpg", "https://s3/x/bbb.jpg"],
        False, company_id=7,
    )

    conn.execute.assert_not_called()
    mock_enqueue.assert_not_called()
    assert conn.executemany.await_args.args[1] == [(3, 2), (2, 3)]
