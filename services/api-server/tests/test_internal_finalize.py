"""Tests for POST /internal/import/products/finalize"""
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
from app.config import settings  # noqa: E402  # см. комментарий выше

ADMIN_TOKEN = settings.ADMIN_TOKEN
URL = "/internal/import/products/finalize"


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
    resp = client.post(URL, json={"company_id": 1, "all_skus": ["A"]})
    assert resp.status_code == 403


@patch("app.services.import_products.ProductImportService.finalize", new_callable=AsyncMock)
@patch("app.routers.internal.resync_company_products")
@patch("app.routers.internal.refresh_company_product_quality_logged")
def test_delete_missing_false_does_not_delete(mock_quality, mock_resync, mock_finalize, client):
    mock_finalize.return_value = {"deleted_products": 0, "deleted_groups": 0, "resync_queued": True}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "all_skus": ["SKU-1"], "delete_missing": False},
    )
    assert resp.status_code == 200
    assert resp.json()["deleted_products"] == 0
    # delete_missing=False передан в сервис
    assert mock_finalize.call_args[0][2] is False


@patch("app.services.import_products.ProductImportService.finalize", new_callable=AsyncMock)
@patch("app.routers.internal.resync_company_products")
@patch("app.routers.internal.refresh_company_product_quality_logged")
def test_delete_missing_true_deletes(mock_quality, mock_resync, mock_finalize, client):
    mock_finalize.return_value = {"deleted_products": 3, "deleted_groups": 1, "resync_queued": True}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "all_skus": ["SKU-1"], "delete_missing": True},
    )
    assert resp.status_code == 200
    assert resp.json()["deleted_products"] == 3
    assert resp.json()["deleted_groups"] == 1
    assert mock_finalize.call_args[0][2] is True


@patch("app.services.import_products.ProductImportService.finalize", new_callable=AsyncMock)
@patch("app.routers.internal.resync_company_products")
@patch("app.routers.internal.refresh_company_product_quality_logged")
def test_empty_groups_always_cleaned(mock_quality, mock_resync, mock_finalize, client):
    mock_finalize.return_value = {"deleted_products": 0, "deleted_groups": 2, "resync_queued": True}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "all_skus": ["SKU-1"], "delete_missing": False},
    )
    assert resp.status_code == 200
    assert resp.json()["deleted_groups"] == 2


@patch("app.services.import_products.ProductImportService.finalize", new_callable=AsyncMock)
@patch("app.routers.internal.resync_company_products")
@patch("app.routers.internal.refresh_company_product_quality_logged")
def test_resync_triggered(mock_quality, mock_resync, mock_finalize, client):
    mock_finalize.return_value = {"deleted_products": 0, "deleted_groups": 0, "resync_queued": True}
    client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "all_skus": ["A"]},
    )
    mock_resync.assert_called_once()


@pytest.mark.asyncio
async def test_delete_missing_products_spares_null_sku_products():
    from app.repositories.products import ProductRepository

    class FakePool:
        def __init__(self):
            self.calls = []

        async def fetch(self, query, *args):
            self.calls.append((query, args))
            # товар без SKU под предикат больше не подпадает — БД его не вернёт
            return [{"id": 11, "sku": "OLD-1"}]

    pool = FakePool()
    repo = ProductRepository(pool)

    deleted = await repo.delete_missing_products(company_id=22, all_skus=["123"])

    assert deleted == [{"product_id": 11, "sku": "OLD-1"}]
    query, args = pool.calls[0]
    # Товар без артикула заведён руками и в выгрузке поставщика появиться не
    # может — сопоставлять нечего, значит и удалять его импорту не за что.
    assert "sku IS NOT NULL AND NOT (sku = ANY($2::text[]))" in query
    assert "sku IS NULL OR" not in query
    assert "RETURNING id, sku" in query
    assert args == (22, ["123"])


@pytest.mark.asyncio
async def test_delete_empty_groups_keeps_groups_with_soft_deleted_products():
    """delete_empty_groups must only target groups with NO product rows at all.

    Группа, в которой остались soft-deleted товары, не «пустая»: её строки
    products всё ещё ссылаются на группу (FK + триггер
    prevent_hard_delete_productgroup), а сами товары нужны для воскрешения
    повторным upsert-ом. Если в NOT EXISTS оставить фильтр deleted_at IS NULL,
    DELETE заденет такие группы → триггер бросит исключение → finalize 500 →
    apply-джоба зависает на шаге finalizing.
    """
    from app.repositories.products import ProductRepository

    class FakePool:
        def __init__(self):
            self.calls = []

        async def execute(self, query, *args):
            self.calls.append((query, args))
            return "DELETE 0"

    pool = FakePool()
    repo = ProductRepository(pool)

    await repo.delete_empty_groups(company_id=22)

    query, args = pool.calls[0]
    assert args == (22,)
    # Подзапрос-проверка пустоты группы НЕ должен фильтровать по deleted_at,
    # иначе группы с одними soft-deleted товарами попадут под DELETE.
    assert "deleted_at" not in query


@patch("app.services.import_products.ProductImportService.finalize", new_callable=AsyncMock)
@patch("app.routers.internal.resync_company_products")
@patch("app.routers.internal.refresh_company_product_quality_logged")
def test_reindex_false_leaves_resync_to_the_importer(
    mock_quality, mock_resync, mock_finalize, client
):
    """Импортёр сам переиндексирует изменённые товары в конце задачи.

    Полный ресинк здесь был бы вторым проходом по каталогу на ту же задачу, и
    к тому же раньше, чем докачались фото.
    """
    mock_finalize.return_value = {"deleted_products": 0, "deleted_groups": 0, "resync_queued": True}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "all_skus": ["A"], "reindex": False},
    )
    assert resp.status_code == 200
    assert resp.json()["resync_queued"] is False
    mock_resync.assert_not_called()
    # Пересчёт заполненности к индексу товаров не относится и остаётся.
    mock_quality.assert_called_once()


REINDEX_URL = "/internal/import/products/reindex"


def test_reindex_requires_token(client):
    resp = client.post(REINDEX_URL, json={"company_id": 1, "product_ids": [1]})
    assert resp.status_code == 403


@pytest.mark.parametrize(
    ("mode", "resync_calls", "targeted_calls"),
    [("none", 0, 0), ("targeted", 0, 1), ("full", 1, 0)],
)
def test_reindex_runs_the_planned_mode_in_background(client, mode, resync_calls, targeted_calls):
    with (
        patch("app.routers.internal.plan_company_products_reindex",
              new=AsyncMock(return_value=mode)) as plan,
        patch("app.routers.internal.resync_company_products") as resync,
        patch("app.routers.internal.reindex_company_product_ids") as targeted,
    ):
        resp = client.post(
            REINDEX_URL,
            headers=_headers(),
            json={"company_id": 5, "product_ids": [3, 1, 3]},
        )

    assert resp.status_code == 202
    assert resp.json() == {"mode": mode, "products": 2}
    assert plan.await_args.args[1:] == (5, 2)
    assert plan.await_args.kwargs == {"full": False}
    assert resync.call_count == resync_calls
    assert targeted.call_count == targeted_calls
    if targeted_calls:
        assert targeted.call_args.args[1:] == (5, [1, 3])
        assert targeted.call_args.kwargs == {"rerank": False}


def test_reindex_passes_rerank_to_the_targeted_pass(client):
    with (
        patch("app.routers.internal.plan_company_products_reindex",
              new=AsyncMock(return_value="targeted")),
        patch("app.routers.internal.reindex_company_product_ids") as targeted,
    ):
        resp = client.post(
            REINDEX_URL,
            headers=_headers(),
            json={"company_id": 5, "product_ids": [1], "rerank": True},
        )

    assert resp.status_code == 202
    assert targeted.call_args.kwargs == {"rerank": True}
