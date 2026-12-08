"""Tests for POST /internal/import/products/upsert-batch"""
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
URL = "/internal/import/products/upsert-batch"

VALID_PRODUCT = {
    "group_key": "G1",
    "sku": "SKU-001",
    "name": "Тестовая плитка",
    "category_id": 5,
    "price": "499.99",
}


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
        URL, json={"company_id": 1, "mode": "validate", "products": [VALID_PRODUCT]}
    )
    assert resp.status_code == 403


@patch("app.services.import_products.ProductImportService.validate_batch", new_callable=AsyncMock)
def test_validate_mode_calls_validate(mock_validate, client):
    mock_validate.return_value = {"SKU-001": {"status": "ok", "errors": [], "product_id": None}}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "mode": "validate", "products": [VALID_PRODUCT]},
    )
    assert resp.status_code == 200
    assert resp.json()["results"]["SKU-001"]["status"] == "ok"
    mock_validate.assert_called_once()


@patch("app.services.import_products.ProductImportService.apply_batch", new_callable=AsyncMock)
def test_apply_mode_creates_product(mock_apply, client):
    mock_apply.return_value = {"SKU-001": {"status": "created", "product_id": 42, "errors": []}}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "mode": "apply", "products": [VALID_PRODUCT]},
    )
    assert resp.status_code == 200
    result = resp.json()["results"]["SKU-001"]
    assert result["status"] == "created"
    assert result["product_id"] == 42


@patch("app.services.import_products.ProductImportService.apply_batch", new_callable=AsyncMock)
def test_apply_mode_idempotent_update(mock_apply, client):
    mock_apply.return_value = {"SKU-001": {"status": "updated", "product_id": 42, "errors": []}}
    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "mode": "apply", "products": [VALID_PRODUCT]},
    )
    assert resp.status_code == 200
    assert resp.json()["results"]["SKU-001"]["status"] == "updated"


@patch(
    "app.repositories.products.ProductRepository.existing_import_product_skus",
    new_callable=AsyncMock,
)
@patch(
    "app.repositories.products.ProductRepository.count_deletable_products",
    new_callable=AsyncMock,
)
def test_existing_skus_endpoint_returns_existing_skus(
    mock_deletable, mock_existing, client
):
    mock_existing.return_value = {"SKU-002", "SKU-001"}
    mock_deletable.return_value = 0

    resp = client.post(
        "/internal/import/products/existing-skus",
        headers=_headers(),
        json={"company_id": 1, "skus": ["SKU-001", "SKU-002", "SKU-003"]},
    )

    assert resp.status_code == 200
    assert resp.json() == {"existing_skus": ["SKU-001", "SKU-002"], "deletable_count": 0}
    mock_existing.assert_awaited_once_with(1, ["SKU-001", "SKU-002", "SKU-003"])


@patch(
    "app.repositories.products.ProductRepository.existing_import_product_skus",
    new_callable=AsyncMock,
)
@patch(
    "app.repositories.products.ProductRepository.count_deletable_products",
    new_callable=AsyncMock,
)
def test_existing_skus_endpoint_returns_deletable_count(
    mock_deletable, mock_existing, client
):
    mock_existing.return_value = {"SKU-001"}
    mock_deletable.return_value = 4

    resp = client.post(
        "/internal/import/products/existing-skus",
        headers=_headers(),
        json={"company_id": 1, "skus": ["SKU-001", "SKU-002"]},
    )

    assert resp.status_code == 200
    assert resp.json() == {"existing_skus": ["SKU-001"], "deletable_count": 4}
    mock_deletable.assert_awaited_once_with(1, ["SKU-001", "SKU-002"])


@pytest.mark.asyncio
async def test_count_deletable_products_uses_same_predicate_as_delete():
    from app.repositories.products import ProductRepository

    class FakePool:
        def __init__(self):
            self.calls = []

        async def fetchval(self, query, *args):
            self.calls.append((query, args))
            return 5

    pool = FakePool()
    repo = ProductRepository(pool)

    count = await repo.count_deletable_products(company_id=22, all_skus=["123", "123"])

    assert count == 5
    query, args = pool.calls[0]
    assert "sku IS NOT NULL AND NOT (sku = ANY($2::text[]))" in query
    assert args == (22, ["123"])  # deduped


@pytest.mark.asyncio
async def test_count_deletable_products_empty_skus_returns_zero_without_query():
    from app.repositories.products import ProductRepository

    class FakePool:
        def __init__(self):
            self.calls = []

        async def fetchval(self, query, *args):
            self.calls.append((query, args))
            return 99

    pool = FakePool()
    repo = ProductRepository(pool)

    count = await repo.count_deletable_products(company_id=22, all_skus=[])

    assert count == 0
    assert pool.calls == []


@pytest.mark.asyncio
async def test_service_validate_error_empty_name():
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo = MagicMock(spec=ProductRepository)
    service = ProductImportService(repo)

    result = await service.validate_batch(company_id=1, raw_products=[
        {"group_key": "G1", "sku": "BAD", "name": "   ", "category_id": 5}
    ])

    assert result["BAD"]["status"] == "error"
    assert any("азвание" in e for e in result["BAD"]["errors"])


@pytest.mark.asyncio
async def test_service_validate_accepts_product_without_category():
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    service = ProductImportService(MagicMock(spec=ProductRepository))
    result = await service.validate_batch(company_id=1, raw_products=[
        {"group_key": "G1", "sku": "SKU-X", "name": "Товар", "category_id": None,
         "source_category_norm": "паркет"},
    ])

    assert result["SKU-X"] == {"status": "ok", "errors": [], "product_id": None}


@pytest.mark.asyncio
async def test_apply_batch_writes_group_without_category_with_its_folder():
    """Товар несопоставленной папки записывается: группа без категории, но с путём."""
    from contextlib import asynccontextmanager

    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    conn = MagicMock()

    @asynccontextmanager
    async def _txn():
        yield

    conn.transaction = _txn
    repo = MagicMock(spec=ProductRepository)
    repo.pool = MagicMock()

    @asynccontextmanager
    async def _acquire():
        yield conn

    repo.pool.acquire = _acquire
    repo.upsert_import_group = AsyncMock(return_value=10)
    repo.fetch_import_groups = AsyncMock(return_value={})
    repo.prefetch_import_product_ids = AsyncMock(return_value={})
    repo.resolve_attributes_bulk = AsyncMock(return_value={})
    repo.bulk_insert_import_products = AsyncMock(return_value={"SKU-N": 99})
    repo.bulk_update_import_products = AsyncMock()
    repo.replace_product_attributes_bulk = AsyncMock()

    result = await ProductImportService(repo).apply_batch(company_id=1, raw_products=[
        {"group_key": "G1", "sku": "SKU-N", "name": "Паркет", "price": 100,
         "category_id": None, "source_category_norm": "паркет"},
    ])

    assert result["SKU-N"]["status"] == "created"
    repo.upsert_import_group.assert_awaited_once_with(
        conn, 1, "G1", None, "паркет", explicit=False
    )


@pytest.mark.asyncio
async def test_apply_batch_bulk_orchestration():
    """apply_batch должен делать bulk-вызовы: prefetch, resolve, insert/update, attrs."""
    from contextlib import asynccontextmanager

    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    conn = MagicMock()

    @asynccontextmanager
    async def _txn():
        yield

    conn.transaction = _txn

    repo = MagicMock(spec=ProductRepository)
    repo.pool = MagicMock()

    @asynccontextmanager
    async def _acquire():
        yield conn

    repo.pool.acquire = _acquire
    repo.upsert_import_group = AsyncMock(return_value=10)
    repo.fetch_import_groups = AsyncMock(return_value={})
    # SKU-EXIST already exists with id 7; SKU-NEW is created with id 99
    repo.prefetch_import_product_ids = AsyncMock(return_value={"SKU-EXIST": 7})
    # Существующий товар отличается ценой: иначе его запись была бы пропущена.
    repo.fetch_import_state = AsyncMock(return_value={7: {
        "group_id": 10, "name": "Старый", "price": 150, "description": None,
        "is_custom": False, "discount_percent": None, "old_price": None,
        "unit": "шт", "quantity": None, "brand": None, "about_product": None,
        "equipment": None, "warranty": None, "extra_info": None,
        "deleted_at": None, "attribute_value_ids": [],
    }})
    repo.resolve_attributes_bulk = AsyncMock(return_value={("Цвет", "Белый"): [555]})
    repo.bulk_insert_import_products = AsyncMock(return_value={"SKU-NEW": 99})
    repo.bulk_update_import_products = AsyncMock()
    repo.replace_product_attributes_bulk = AsyncMock()

    service = ProductImportService(repo)
    result = await service.apply_batch(company_id=1, raw_products=[
        {"group_key": "G1", "sku": "SKU-NEW", "name": "Новый", "category_id": 5,
         "price": 100, "attributes": {"Цвет": "Белый"}},
        {"group_key": "G1", "sku": "SKU-EXIST", "name": "Старый", "category_id": 5, "price": 200},
    ])

    assert result["SKU-NEW"]["status"] == "created"
    assert result["SKU-NEW"]["product_id"] == 99
    assert result["SKU-EXIST"]["status"] == "updated"
    assert result["SKU-EXIST"]["product_id"] == 7

    # bulk-вызовы выполнены ровно по разу
    repo.resolve_attributes_bulk.assert_awaited_once()
    repo.bulk_insert_import_products.assert_awaited_once()
    repo.bulk_update_import_products.assert_awaited_once()
    repo.replace_product_attributes_bulk.assert_awaited_once()

    # атрибут привязан к новому товару (id 99 → av_id 555, sort 0)
    _, attr_rows = repo.replace_product_attributes_bulk.await_args.args[1:3]
    assert (99, 555, 0) in attr_rows


@pytest.mark.asyncio
async def test_service_validate_invalid_price_per_sku():
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo = MagicMock(spec=ProductRepository)
    service = ProductImportService(repo)

    result = await service.validate_batch(company_id=1, raw_products=[
        {"group_key": "G1", "sku": "BAD", "name": "Диван", "category_id": 5, "price": -1},
        {"group_key": "G1", "sku": "GOOD", "name": "Диван", "category_id": 5, "price": 1},
    ])

    assert result["BAD"]["status"] == "error"
    assert result["GOOD"]["status"] == "ok"


@pytest.mark.asyncio
async def test_upsert_import_group_never_clears_existing_category():
    """Строка без категории не стирает категорию существующей группы.

    Товары, записанные до появления очереди категорий, имеют категорию, а их
    папки числятся несопоставленными (компания 62: 11 папок, 3037 опубликованных
    товаров). Если импорт писал бы NULL как есть, первый синк снял бы их с
    витрины. Снимать категорию может только возврат папки в очередь.
    """
    from app.repositories.products import ProductRepository

    conn = MagicMock()
    conn.fetchrow = AsyncMock(return_value={"id": 10})
    repo = ProductRepository(MagicMock())

    group_id = await repo.upsert_import_group(conn, 62, "G1", None, "обои")

    assert group_id == 10
    sql, *args = conn.fetchrow.await_args.args
    assert args == [62, None, "G1", "обои"]
    normalized = " ".join(sql.split())
    assert "ELSE COALESCE(EXCLUDED.category_id, mydb.productgroup.category_id) END" in normalized
    assert "source_category_norm = EXCLUDED.source_category_norm" in normalized


@pytest.mark.asyncio
async def test_upsert_import_group_keeps_manual_category():
    """Категорию, выбранную человеком, фид не переписывает — даже с сопоставленной папкой."""
    from app.repositories.products import ProductRepository

    conn = MagicMock()
    conn.fetchrow = AsyncMock(return_value={"id": 10})
    await ProductRepository(MagicMock()).upsert_import_group(conn, 41, "G1", 8, "декор")

    normalized = " ".join(conn.fetchrow.await_args.args[0].split())
    assert (
        "category_id = CASE WHEN mydb.productgroup.category_source = 'manual' "
        "AND mydb.productgroup.category_id IS NOT NULL THEN mydb.productgroup.category_id"
    ) in normalized
    assert (
        "category_source = CASE WHEN mydb.productgroup.category_source = 'manual' "
        "AND mydb.productgroup.category_id IS NOT NULL THEN 'manual' ELSE 'import' END"
    ) in normalized


# ── категория номером из выгрузки: [#id] ────────────────────────────────────


def _apply_repo():
    from contextlib import asynccontextmanager

    from app.repositories.products import ProductRepository

    conn = MagicMock()

    @asynccontextmanager
    async def _txn():
        yield

    conn.transaction = _txn
    repo = MagicMock(spec=ProductRepository)
    repo.pool = MagicMock()

    @asynccontextmanager
    async def _acquire():
        yield conn

    repo.pool.acquire = _acquire
    repo.upsert_import_group = AsyncMock(return_value=10)
    repo.fetch_import_groups = AsyncMock(return_value={})
    repo.prefetch_import_product_ids = AsyncMock(return_value={})
    repo.resolve_attributes_bulk = AsyncMock(return_value={})
    repo.bulk_insert_import_products = AsyncMock(return_value={"SKU-E": 99})
    repo.bulk_update_import_products = AsyncMock()
    repo.replace_product_attributes_bulk = AsyncMock()
    return repo, conn


_EXPLICIT_ROW = {
    "group_key": "G1", "sku": "SKU-E", "name": "Диван", "price": 100,
    "category_id": 42, "source_category_norm": None, "category_explicit": True,
}


@pytest.mark.asyncio
async def test_apply_batch_puts_explicit_category_as_manual():
    """`[#42]` из файла — выбор человека: группа пишется с explicit, путь не трогается."""
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo, conn = _apply_repo()
    with patch.object(
        ProductRepository, "check_import_categories", AsyncMock(return_value={})
    ) as check:
        result = await ProductImportService(repo).apply_batch(
            company_id=1, raw_products=[dict(_EXPLICIT_ROW)]
        )

    assert result["SKU-E"]["status"] == "created"
    check.assert_awaited_once_with(conn, [42])
    repo.upsert_import_group.assert_awaited_once_with(
        conn, 1, "G1", 42, None, explicit=True
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(("reason", "text"), [
    ("not_found", "Категория [#42] не найдена"),
    ("not_verified", "Категория [#42] ещё не проверена"),
])
async def test_apply_batch_rejects_unusable_explicit_category(reason, text):
    """Негодный номер — ошибка строки, а не товар без категории."""
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo, _ = _apply_repo()
    folder_row = {
        "group_key": "G2", "sku": "SKU-F", "name": "Кресло", "price": 5,
        "category_id": 7, "source_category_norm": "кресла",
    }
    repo.bulk_insert_import_products = AsyncMock(return_value={"SKU-F": 98})
    with patch.object(
        ProductRepository, "check_import_categories", AsyncMock(return_value={42: reason})
    ), patch.object(
        ProductRepository, "current_import_categories", AsyncMock(return_value={})
    ):
        result = await ProductImportService(repo).apply_batch(
            company_id=1, raw_products=[dict(_EXPLICIT_ROW), folder_row]
        )

    assert result["SKU-E"]["status"] == "error"
    assert result["SKU-E"]["errors"][0].startswith(text)
    assert result["SKU-F"]["status"] == "created"
    repo.upsert_import_group.assert_awaited_once()
    assert repo.upsert_import_group.await_args.args[2] == "G2"


@pytest.mark.asyncio
async def test_folder_target_is_not_checked_as_explicit():
    """Цель папки проверять не надо: номер пришёл из сопоставления, не из файла."""
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo, _ = _apply_repo()
    with patch.object(ProductRepository, "check_import_categories", AsyncMock()) as check:
        await ProductImportService(repo).apply_batch(company_id=1, raw_products=[
            {"group_key": "G1", "sku": "SKU-E", "name": "Диван", "price": 1,
             "category_id": 42, "source_category_norm": "диваны"},
        ])

    check.assert_not_awaited()


@pytest.mark.asyncio
async def test_validate_batch_reports_unusable_explicit_category():
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo, _ = _apply_repo()
    with patch.object(
        ProductRepository, "check_import_categories",
        AsyncMock(return_value={42: "not_verified"}),
    ), patch.object(
        ProductRepository, "current_import_categories", AsyncMock(return_value={})
    ):
        result = await ProductImportService(repo).validate_batch(
            company_id=1, raw_products=[dict(_EXPLICIT_ROW)]
        )

    assert result["SKU-E"]["status"] == "error"


@pytest.mark.asyncio
async def test_explicit_group_upsert_keeps_folder_and_marks_manual():
    from app.repositories.products import ProductRepository

    conn = MagicMock()
    conn.fetchrow = AsyncMock(return_value={"id": 5})

    group_id = await ProductRepository(MagicMock()).upsert_import_group(
        conn, 1, "G1", 42, None, explicit=True
    )

    assert group_id == 5
    sql = conn.fetchrow.await_args.args[0]
    assert "'manual'" in sql
    assert "source_category_norm" not in sql
    assert conn.fetchrow.await_args.args[1:] == (1, 42, "G1")


# ── фото не изменились: импортёру незачем гонять шаг фото ───────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(("incoming", "expected"), [
    (["https://s3/a.jpg", "https://s3/b.jpg"], True),
    (["https://s3/b.jpg", "https://s3/a.jpg"], False),
    (["https://s3/a.jpg"], False),
    (None, None),
    # Фид поставщика: ссылки его, сверяются с адресами, с которых фото скачаны.
    (["https://shop/a.jpg", "https://shop/b.jpg"], True),
    (["https://shop/a.jpg", "https://shop/new.jpg"], False),
    (["https://shop/b.jpg", "https://shop/a.jpg"], False),
])
async def test_apply_batch_reports_whether_images_are_unchanged(incoming, expected):
    from app.services.import_products import ProductImportService

    repo, _ = _apply_repo()
    repo.prefetch_import_product_ids = AsyncMock(return_value={"SKU-E": 7})
    repo.fetch_import_state = AsyncMock(return_value={7: {
        "group_id": 10, "name": "Диван", "price": 100, "description": None,
        "is_custom": False, "discount_percent": None, "old_price": None,
        "unit": "шт", "quantity": None, "brand": None, "about_product": None,
        "equipment": None, "warranty": None, "extra_info": None,
        "deleted_at": None, "is_published": True, "attribute_value_ids": [],
        "image_urls": ["https://s3/a.jpg", "https://s3/b.jpg"],
        "source_image_urls": ["https://shop/a.jpg", "https://shop/b.jpg"],
    }})
    row = {"group_key": "G1", "sku": "SKU-E", "name": "Диван", "price": 100,
           "category_id": 5, "source_category_norm": "диваны"}
    if incoming is not None:
        row["image_urls"] = incoming

    result = await ProductImportService(repo).apply_batch(company_id=1, raw_products=[row])

    assert result["SKU-E"]["status"] == "updated"
    assert result["SKU-E"]["images_unchanged"] is expected
    # Сравнение фото товар не меняет: всё остальное в строке то же.
    assert result["SKU-E"]["changed"] is False


@pytest.mark.asyncio
async def test_new_product_has_no_images_verdict():
    from app.services.import_products import ProductImportService

    repo, _ = _apply_repo()
    row = {"group_key": "G1", "sku": "SKU-E", "name": "Диван", "price": 100,
           "category_id": 5, "source_category_norm": "диваны",
           "image_urls": ["https://s3/a.jpg"]}

    result = await ProductImportService(repo).apply_batch(company_id=1, raw_products=[row])

    assert result["SKU-E"]["status"] == "created"
    assert result["SKU-E"]["images_unchanged"] is None


# ── группа, заведённая руками, получает ключ, а не двойника ─────────────────


@pytest.mark.asyncio
async def test_apply_batch_adopts_keyless_groups_before_reading_them():
    from app.services.import_products import ProductImportService

    repo, conn = _apply_repo()
    repo.bulk_insert_import_products = AsyncMock(return_value={"A": 1, "B": 2})
    calls = []
    repo.adopt_keyless_import_groups = AsyncMock(
        side_effect=lambda *a: calls.append("adopt") or 1
    )
    repo.fetch_import_groups = AsyncMock(
        side_effect=lambda *a: calls.append("groups") or {}
    )

    await ProductImportService(repo).apply_batch(company_id=1, raw_products=[
        {"group_key": "G1", "sku": "A", "name": "Диван", "price": 1,
         "category_id": 5, "source_category_norm": "диваны"},
        {"group_key": "G1", "sku": "B", "name": "Диван", "price": 1,
         "category_id": 5, "source_category_norm": "диваны"},
    ])

    repo.adopt_keyless_import_groups.assert_awaited_once_with(
        conn, 1, [("G1", "A"), ("G1", "B")]
    )
    assert calls[:2] == ["adopt", "groups"]


@pytest.mark.asyncio
async def test_adopt_keyless_groups_sql():
    from app.repositories.products import ProductRepository

    conn = MagicMock()
    conn.execute = AsyncMock(return_value="UPDATE 2")

    adopted = await ProductRepository.adopt_keyless_import_groups(
        conn, 7, [("K1", "A"), ("K2", "B")]
    )

    assert adopted == 2
    sql, *args = conn.execute.await_args.args
    assert args == [7, ["K1", "K2"], ["A", "B"]]
    assert "import_group_key IS NULL" in sql
    assert "deleted_at IS NULL" in sql
    assert await ProductRepository.adopt_keyless_import_groups(conn, 7, []) == 0



@pytest.mark.asyncio
async def test_unverified_category_is_fine_when_product_already_sits_there():
    """Выгрузка пишет товару его же непроверенную категорию — это не перенос."""
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo, conn = _apply_repo()
    moving = {**_EXPLICIT_ROW, "sku": "SKU-M", "group_key": "G2"}
    with patch.object(
        ProductRepository, "check_import_categories",
        AsyncMock(return_value={42: "not_verified"}),
    ), patch.object(
        ProductRepository, "current_import_categories",
        AsyncMock(return_value={"SKU-E": 42, "SKU-M": 7}),
    ) as current:
        result = await ProductImportService(repo).validate_batch(
            company_id=1, raw_products=[dict(_EXPLICIT_ROW), moving]
        )

    current.assert_awaited_once_with(conn, 1, ["SKU-E", "SKU-M"])
    assert result["SKU-E"]["status"] == "ok"
    assert result["SKU-M"]["status"] == "error"


# ── характеристики ищутся мимо регистра ─────────────────────────────────────


@pytest.mark.asyncio
async def test_resolve_attributes_reuses_names_and_values_ignoring_case():
    """«Класс защиты ip = Ip65» из файла — это заведённые «Класс защиты IP» и «IP65»."""
    from app.repositories.products import ProductRepository

    inserts = []

    async def fetch(sql, *args):
        if "INSERT" in sql:
            inserts.append(sql)
            return []
        if "attribute_name_mappings" in sql:
            return []  # соответствия имён (NEC-590) про это имя нет
        if "JOIN mydb.attributes a ON mydb.attr_value_key(a.name)" in sql:
            # Имя, как и значение, сравнивает база по ключу: в запрос уходит
            # как прислано. Живая проверка — tests/test_attribute_names_integration.py.
            assert args == (["Класс защиты ip"],)
            return [{"name": "Класс защиты ip", "id": 924}]
        if "regexp_split_to_table" in sql:
            # Значение сравнивает база по mydb.attr_value_key: в запрос уходит
            # как прислано, а не приведённым в Python, и «Ip65» находит
            # канонический «IP65». Живая проверка правила —
            # tests/test_attribute_mappings_integration.py.
            assert args == ([924], ["Ip65"])
            return [{"aid": 924, "raw": "Ip65", "ord": 1, "ids": [5001]}]
        return []

    conn = MagicMock()
    conn.fetch = fetch
    async def execute(sql, *args):
        # Замок записи значений берётся всегда. Имя заводится одним запросом
        # «если такого ключа ещё нет» — для заведённого он ничего не вставляет;
        # значений же вставлять нечего.
        if "INSERT INTO mydb.attributes" in sql:
            assert "NOT EXISTS" in sql and "mydb.attr_value_key(a.name)" in sql
            return
        assert "INSERT" not in sql, "вставлять нечего"

    conn.execute = execute

    result = await ProductRepository.resolve_attributes_bulk(
        conn, {("Класс защиты ip", "Ip65")}
    )

    assert result == {("Класс защиты ip", "Ip65"): [5001]}
    assert inserts == []
