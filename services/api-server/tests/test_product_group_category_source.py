"""Категория, записанная человеком, помечается 'manual' (миграция 170)."""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.product_groups import ProductGroupCreate, ProductGroupResponse, ProductGroupUpdate
from app.repositories.product_groups import ProductGroupRepository

pytestmark = pytest.mark.asyncio


def _pool():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={"id": 50})
    return pool


async def test_group_created_by_person_is_manual():
    pool = _pool()
    await ProductGroupRepository(pool).create_product_group(ProductGroupCreate(category_id=11, company_id=2))
    assert "'manual'" in pool.fetchrow.await_args.args[0]


async def test_category_change_marks_group_manual():
    pool = _pool()
    await ProductGroupRepository(pool).update_product_group(50, ProductGroupUpdate(category_id=11))
    sql, *values = pool.fetchrow.await_args.args
    assert "category_source = 'manual'" in sql
    assert values == [11, 50]


async def test_update_without_category_keeps_the_flag():
    pool = _pool()
    await ProductGroupRepository(pool).update_product_group(50, ProductGroupUpdate(is_active=False))
    assert "category_source" not in pool.fetchrow.await_args.args[0]


async def test_response_tells_whether_group_came_from_import_without_leaking_the_key():
    row = {
        "id": 50, "category_id": 11, "company_id": 2, "is_active": True,
        "created_at": datetime(2026, 9, 14, tzinfo=UTC), "category_source": "manual",
        "import_group_key": "95066/00", "source_category_norm": "мебель > диваны",
    }
    data = ProductGroupResponse.model_validate(row).model_dump()
    assert data["from_import"] is True
    assert data["category_source"] == "manual"
    assert "import_group_key" not in data
    assert "source_category_norm" not in data


async def test_group_with_import_key_but_no_folder_is_not_from_import():
    """Товар из кабинета, загруженный файлом выгрузки: ключ есть, папки нет."""
    row = {
        "id": 52, "category_id": None, "company_id": 2,
        "created_at": datetime(2026, 9, 17, tzinfo=UTC), "category_source": "manual",
        "import_group_key": "12213", "source_category_norm": None,
    }
    data = ProductGroupResponse.model_validate(row).model_dump()
    assert data["from_import"] is False


async def test_response_for_hand_made_group():
    row = {"id": 51, "category_id": 11, "company_id": 2, "created_at": datetime(2026, 9, 14, tzinfo=UTC)}
    data = ProductGroupResponse.model_validate(row).model_dump()
    assert data["from_import"] is False
    assert data["category_source"] == "import"
