"""Typesense-синк скрывает soft-deleted товары и убирает их из индекса."""
import inspect
import os
import sys
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

from app.typesense import reindex, sync  # noqa: E402
from app.utils.project_product_sql import public_project_product_sql  # noqa: E402

pytestmark = pytest.mark.asyncio


def test_sync_queries_exclude_deleted():
    assert "p.deleted_at IS NULL" in sync._PRODUCT_QUERY
    assert "p.deleted_at IS NULL" in sync._COMPANY_PRODUCTS_QUERY
    assert "p.deleted_at IS NULL" in sync._CATEGORY_PRODUCTS_QUERY


def test_reindex_query_excludes_deleted():
    src = inspect.getsource(reindex)
    assert "p.deleted_at IS NULL" in src


def test_project_queries_count_visible_products():
    """Число товаров проекта считается по видимым товарам, а не по строкам связи.

    `project_products` переживает мягкое удаление товара импортом и снятие
    верификации с компании, и счёт по связям обещал в поиске товары, которых
    карточка проекта уже не показывает. Правило то же, что у карточки.
    """
    rule = public_project_product_sql("pr")
    for query in (sync._PROJECT_QUERY, reindex._PROJECTS_QUERY):
        assert "COUNT(DISTINCT ip.product_id)" not in query
        assert f"{rule}) AS product_count" in query
    assert "pc.is_verified" in rule
    assert "pr.is_published" in rule


async def test_project_ids_with_products_empty_input_does_not_query():
    pool = AsyncMock()
    assert await sync.project_ids_with_products(pool, []) == []
    pool.fetch.assert_not_awaited()


async def test_resync_projects_with_company_products(monkeypatch):
    # Импорт снёс/воскресил товары компании → проекты с ними переиндексируются.
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[{"project_id": 7}, {"project_id": 9}])
    upsert = AsyncMock()
    monkeypatch.setattr(sync, "fetch_and_upsert_project", upsert)

    await sync.resync_projects_with_company_products(pool, 22)

    assert [call.args[1] for call in upsert.await_args_list] == [7, 9]


async def test_fetch_and_upsert_removes_deleted_from_index(monkeypatch):
    # row=None (товар удалён/отсутствует) → удаляем документ из индекса
    pool = AsyncMock()
    pool.fetchrow = AsyncMock(return_value=None)
    deleted = AsyncMock()
    monkeypatch.setattr(sync, "delete_product", deleted)

    await sync.fetch_and_upsert_product(pool, 123)

    deleted.assert_awaited_once_with(123)


async def test_product_sync_recounts_its_projects(monkeypatch):
    """Товар сменил видимость (снят с публикации, удалён) — его интерьеры
    пересчитывают число товаров вместе с документом товара."""
    pool = AsyncMock()
    pool.fetchrow = AsyncMock(return_value=None)
    pool.fetch = AsyncMock(return_value=[{"project_id": 180}])
    monkeypatch.setattr(sync, "delete_product", AsyncMock())
    upsert = AsyncMock()
    monkeypatch.setattr(sync, "fetch_and_upsert_project", upsert)

    await sync.fetch_and_upsert_product(pool, 123)

    assert pool.fetch.await_args.args[1] == [123]
    assert [call.args[1] for call in upsert.await_args_list] == [180]


async def test_company_resync_recounts_its_projects(monkeypatch):
    """Компанию лишили верификации — её товары ушли с витрины, а с ними и
    число товаров в интерьерах, где они лежат."""
    monkeypatch.setattr(sync, "_resync_products", AsyncMock(return_value=True))
    recount = AsyncMock()
    monkeypatch.setattr(sync, "resync_projects_with_company_products", recount)

    assert await sync.resync_company_products(AsyncMock(), 62) is True

    recount.assert_awaited_once()
    assert recount.await_args.args[1] == 62


async def test_group_resync_recounts_their_projects(monkeypatch):
    """Папке назначили или сняли категорию — товар без категории в интерьере
    не показывается."""
    pool = AsyncMock()
    monkeypatch.setattr(sync, "get_typesense_bulk_client", lambda: object())
    monkeypatch.setattr(sync, "_fetch_product_rows", AsyncMock(return_value=[]))
    pool.fetch = AsyncMock(return_value=[{"project_id": 5}])
    upsert = AsyncMock()
    monkeypatch.setattr(sync, "fetch_and_upsert_project", upsert)

    await sync.resync_product_groups(pool, [1, 2])

    assert pool.fetch.await_args.args[1] == [1, 2]
    assert [call.args[1] for call in upsert.await_args_list] == [5]
