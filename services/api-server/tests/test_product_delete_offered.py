"""DELETE товара, который держит предложение комплектации: мягкое удаление, в остальном как обычное."""

import inspect
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.exceptions import CategoryExists
from app.main import app
from app.models import UserType
from app.repositories.categories import CategoryRepository
from app.routers.products import get_product_service
from app.services.products import ProductService
from app.utils import security


@pytest.mark.asyncio
async def test_suggested_category_with_hidden_product_is_refused_before_the_trigger():
    """Группа с мягко удалённым товаром не удаляется: без проверки триггер дал бы RaiseError и 500."""
    conn = MagicMock(fetchrow=AsyncMock(return_value={"id": 5}), fetchval=AsyncMock(side_effect=[False, True]))
    conn.execute = AsyncMock()
    conn.transaction.return_value.__aenter__ = AsyncMock(return_value=None)
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    with pytest.raises(CategoryExists):
        await CategoryRepository(pool).delete_suggestion(5, 1)
    assert "deleted_at" not in conn.fetchval.await_args_list[1].args[0]
    conn.execute.assert_not_awaited()


def test_discount_counts_skip_soft_deleted_picks():
    from app.repositories.company_discounts import _SELECTION_COUNTS, CompanyDiscountRepository

    assert "p.deleted_at IS NULL" in _SELECTION_COUNTS
    source = inspect.getsource(CompanyDiscountRepository.summary)
    assert "WHERE x.discount_id = cd.id AND p.deleted_at IS NULL)::int AS products_count" in source


@pytest.mark.parametrize("product_id", ["0", str(2**31), "99999999999999999999"])
def test_delete_route_refuses_ids_outside_the_column(product_id):
    app.dependency_overrides[security.get_current_user] = lambda: {"id": 1, "user_type": UserType.ADMIN}
    app.dependency_overrides[get_product_service] = lambda: MagicMock(delete_product=AsyncMock())
    try:
        with TestClient(app) as client:
            assert client.delete(f"/api/products/{product_id}").status_code == 422
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("physically", [True, False])
async def test_delete_behaves_the_same_either_way(physically):
    product_repo = MagicMock()
    product_repo.get_by_id = AsyncMock(return_value={"company_id": 3})
    product_repo.delete = AsyncMock(return_value=physically)
    service = ProductService(product_repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())

    with (
        patch("app.services.products.ts_sync") as ts,
        patch("app.services.products.record_user_activity", new=AsyncMock()) as journal,
        patch("app.services.products.schedule_release") as release,
        patch("app.services.products.asyncio.create_task"),
    ):
        ts.project_ids_with_products = AsyncMock(return_value=[])
        await service.delete_product(7, {"id": 1, "user_type": UserType.ADMIN})

    ts.delete_product.assert_called_once_with(7)
    assert journal.await_args.kwargs["entity_id"] == 7
    release.assert_not_called()
