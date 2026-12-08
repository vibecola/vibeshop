# tests/test_reindex.py
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.typesense.reindex import reindex_catalog, reindex_products, reindex_specialists

# ── helpers ──────────────────────────────────────────────────────────────────

class _MockRow:
    """Мок-объект asyncpg.Record, поддерживающий dict() и индексацию."""
    def __init__(self, data: dict):
        self._data = data

    def __getitem__(self, key):
        return self._data[key]

    def __iter__(self):
        return iter(self._data.keys())

    def keys(self):
        return self._data.keys()

    def get(self, key, default=None):
        return self._data.get(key, default)


def _make_pool(rows: list[dict]):
    """Возвращает мок asyncpg.Pool, чей .fetch() отдаёт rows."""
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[_MockRow(r) for r in rows])
    pool.close = AsyncMock()
    return pool


def _mock_ts_client(collection_name: str):
    """Возвращает мок Typesense-клиента с коллекцией collection_name."""
    client = MagicMock()
    collection = MagicMock()
    client.collections.__getitem__ = MagicMock(return_value=collection)
    collection.documents.import_ = MagicMock(return_value=[{"success": True}] * 10)
    return client, collection


# ── products ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_reindex_products_calls_import():
    """Проверяет что reindex_products вызывает documents.import_ хотя бы один раз."""
    rows = [
        {
            "id": i, "name": f"Product {i}", "description": None, "sku": f"SKU{i}",
            "price": 100.0, "old_price": None, "is_published": True, "is_verified": True,
            "search_attributes": {}, "created_at": None,
            "category_id": 1, "category_name": "Тест",
            "category_ancestor_ids": None, "parent_category_name": None,
            "company_id": None, "image_url": None,
            "category_is_verified": True,
        }
        for i in range(1, 6)
    ]
    pool = _make_pool(rows)
    client, collection = _mock_ts_client("products")

    with patch("app.typesense.reindex.get_typesense_client", return_value=client), \
         patch("asyncio.to_thread", new=AsyncMock(side_effect=lambda fn, *a, **kw: fn(*a, **kw))):
        ok, errors = await reindex_products(pool)

    assert ok == 5
    assert errors == 0
    collection.documents.import_.assert_called()


@pytest.mark.asyncio
async def test_reindex_products_empty():
    """Пустая БД — нет вызовов import_, ok=0."""
    pool = _make_pool([])
    pool.fetch = AsyncMock(return_value=[])
    client, collection = _mock_ts_client("products")

    with patch("app.typesense.reindex.get_typesense_client", return_value=client), \
         patch("asyncio.to_thread", new=AsyncMock(side_effect=lambda fn, *a, **kw: fn(*a, **kw))):
        ok, errors = await reindex_products(pool)

    assert ok == 0
    assert errors == 0
    collection.documents.import_.assert_not_called()


@pytest.mark.asyncio
async def test_reindex_products_reads_past_pool_command_timeout():
    """Полный срез товаров дольше 30 с пула — таймаут задаётся на сам запрос."""
    pool = _make_pool([])
    client, _ = _mock_ts_client("products")

    with patch("app.typesense.reindex.get_typesense_client", return_value=client):
        await reindex_products(pool)

    assert pool.fetch.call_args.kwargs["timeout"] > 30


# ── specialists ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_reindex_specialists_calls_import():
    """Проверяет что reindex_specialists вызывает documents.import_."""
    rows = [
        {
            "id": 1, "full_name": "Иван", "about": None, "role": "designer",
            "experience_years": 3, "avatar_thumbnail": None,
            "is_active": True, "is_verified": True, "is_nationwide": False,
            "company_name": None, "projects_count": 4, "specializations": [], "city_ids": [],
        }
    ]
    pool = _make_pool(rows)
    client, collection = _mock_ts_client("specialists")

    with patch("app.typesense.reindex.get_typesense_client", return_value=client), \
         patch("asyncio.to_thread", new=AsyncMock(side_effect=lambda fn, *a, **kw: fn(*a, **kw))):
        ok, errors = await reindex_specialists(pool)

    assert ok == 1
    assert errors == 0
    docs = collection.documents.import_.call_args.args[0]
    assert docs[0]["projects_count"] == 4


# ── catalog ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_reindex_catalog_combines_categories_and_rooms():
    """Проверяет что catalog индексирует и категории, и комнаты."""
    categories = [{"id": 1, "name": "Плитка", "parent_id": None, "image_url": None, "sort_order": 1}]
    rooms      = [{"id": 1, "name": "Кухня",  "image_url": None, "sort_order": 1}]

    pool = AsyncMock()
    pool.fetch = AsyncMock(side_effect=[categories, rooms])
    pool.close = AsyncMock()

    client, collection = _mock_ts_client("catalog")
    collection.documents.import_ = MagicMock(return_value=[{"success": True}])

    with patch("app.typesense.reindex.get_typesense_client", return_value=client), \
         patch("asyncio.to_thread", new=AsyncMock(side_effect=lambda fn, *a, **kw: fn(*a, **kw))):
        ok, errors = await reindex_catalog(pool)

    # 1 категория + 1 комната = 2 документа
    assert ok == 2
    assert errors == 0
