"""Выгрузка каталога и загрузка её обратно: всё вокруг файла.

- категория номером проходит конвейер мимо очереди папок;
- api-server получает `category_explicit`;
- фото из нашего бакета не скачиваются заново;
- выгрузка читает api-server страницами и отказывает на слишком большом каталоге;
- ручка отдаёт файл.
"""

from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from catalog_importer.api.routes.imports import router
from catalog_importer.clients import s3
from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.services import catalog_export
from catalog_importer.workers import image_runner
from catalog_importer.workers.errors import RetriableError
from catalog_importer.workers.pipeline.categories import resolve_row_categories
from catalog_importer.workers.pipeline.mapping import map_row_to_payload


def _row(sku: str, *, category: str | None = None, category_id: int | None = None) -> ProductRow:
    return ProductRow(
        row_number=2, sku=sku, name=sku, price=Decimal("1"), old_price=None,
        quantity=None, unit=None, group_key=None, category_source=category,
        brand=None, image_urls=(), about_product=None, equipment=None,
        warranty=None, extra_info=None, description=None, is_custom=False,
        is_published=True, characteristics=(), category_id=category_id,
    )


class _Pool:
    """Сопоставлена одна папка: «диваны» → 5."""

    async def fetch(self, sql, company_id, norms):
        return [
            {"source_path_norm": norm, "target_category_id": 5}
            for norm in norms if norm == "диваны"
        ]


# ── конвейер ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_explicit_category_bypasses_folder_queue():
    rows = [
        _row("A", category_id=42),
        _row("B", category="Диваны"),
        _row("C", category="Кресла"),
        _row("D"),
    ]

    resolution = await resolve_row_categories(_Pool(), 1, rows)

    assert [(row.sku, cid, norm) for row, cid, norm in resolution.to_send] == [
        ("A", 42, None), ("B", 5, "диваны"), ("C", None, "кресла"),
    ]
    assert resolution.seen_norms == ["диваны", "кресла"]
    assert [norm for norm, _ in resolution.pending_entries] == ["кресла"]
    assert resolution.no_category == 1


def test_payload_marks_explicit_category_only_when_given():
    explicit = map_row_to_payload(_row("A", category_id=42), 42, None)
    folder = map_row_to_payload(_row("B", category="Диваны"), 5, "диваны")

    assert explicit["category_id"] == 42
    assert explicit["category_explicit"] is True
    assert explicit["source_category_norm"] is None
    # Тело прежнее: старый api-server ничего нового не увидит.
    assert "category_explicit" not in folder


# ── фото из нашего бакета ───────────────────────────────────────────────────


def _image_deps(storage) -> SimpleNamespace:
    return SimpleNamespace(
        redis=AsyncMock(), image_http=AsyncMock(), image_download_timeout_s=10,
        image_download_max_bytes=1000, image_upload_bucket="products/imports",
        storage=storage,
    )


@pytest.mark.asyncio
async def test_own_bucket_photo_is_not_downloaded(monkeypatch):
    download = AsyncMock()
    monkeypatch.setattr(image_runner, "download_image", download)
    storage = SimpleNamespace(
        existing_own_image=AsyncMock(return_value=("https://s3/b/a.jpg", "https://s3/b/a_thumb512.webp")),
        upload_image=AsyncMock(),
    )

    result = await image_runner.handle_image_task(
        _image_deps(storage), {"source_url": "https://s3/b/a.jpg"}
    )

    assert result == ("https://s3/b/a.jpg", "https://s3/b/a_thumb512.webp")
    download.assert_not_awaited()
    storage.upload_image.assert_not_awaited()


@pytest.mark.asyncio
async def test_foreign_photo_is_downloaded_as_before(monkeypatch):
    downloaded = SimpleNamespace(content=b"x", content_type="image/jpeg", filename="a.jpg")
    monkeypatch.setattr(image_runner, "download_image", AsyncMock(return_value=downloaded))
    storage = SimpleNamespace(
        existing_own_image=AsyncMock(return_value=None),
        upload_image=AsyncMock(return_value={"public_url": "https://s3/new.jpg", "variants": {}}),
    )

    url, _ = await image_runner.handle_image_task(
        _image_deps(storage), {"source_url": "https://supplier/a.jpg"}
    )

    assert url == "https://s3/new.jpg"


@pytest.mark.asyncio
async def test_existing_own_image_finds_object_and_thumbnail(monkeypatch):
    monkeypatch.setattr(s3, "_public_base", "https://storage/bucket")
    present = {"products/imports/abc.jpg", "products/imports/abc_thumb.webp"}

    async def exists(key):
        return key in present

    monkeypatch.setattr(s3, "_object_exists", exists)

    assert await s3.existing_own_image("https://storage/bucket/products/imports/abc.jpg") == (
        "https://storage/bucket/products/imports/abc.jpg",
        "https://storage/bucket/products/imports/abc_thumb.webp",
    )
    assert await s3.existing_own_image("https://storage/bucket/products/imports/gone.jpg") is None
    assert await s3.existing_own_image("https://storage/bucket-other/abc.jpg") is None
    assert await s3.existing_own_image("https://example.com/abc.jpg") is None


# ── сборка выгрузки ─────────────────────────────────────────────────────────


def _product(product_id: int, **overrides) -> dict:
    product = {
        "id": product_id, "sku": f"S-{product_id}", "name": "Диван", "price": "10.00",
        "old_price": None, "quantity": None, "unit": "шт", "brand": None,
        "is_custom": False, "is_published": True, "about_product": None,
        "equipment": None, "warranty": None, "extra_info": None, "description": None,
        "group_id": product_id, "import_group_key": None, "group_size": 1,
        "category_id": 42, "category_source": "import",
        "source_category_norm": "мебель > диваны", "images": [], "attributes": [],
    }
    product.update(overrides)
    return product


class _MappingsPool:
    def __init__(self):
        self.calls = []

    async def fetch(self, sql, company_id, norms):
        self.calls.append((company_id, list(norms)))
        return [{"source_path_norm": "мебель > диваны", "source_path_raw": "Мебель > Диваны"}]


@pytest.mark.asyncio
async def test_export_reads_pages_until_the_end():
    api = MagicMock()
    api.export_products_page = AsyncMock(side_effect=[
        {"products": [_product(1), _product(2, sku=None)], "next_after_id": 2,
         "total": 3, "categories": {"42": "Мебель / Диваны"}},
        {"products": [_product(3, category_source="manual")], "next_after_id": None,
         "categories": {"42": "Мебель / Диваны"}},
    ])
    pool = _MappingsPool()

    result = await catalog_export.export_catalog(
        pool, api, 7, category_ids=[42], include_uncategorized=False
    )

    assert [call.kwargs["after_id"] for call in api.export_products_page.await_args_list] == [0, 2]
    assert api.export_products_page.await_args.kwargs["category_ids"] == [42]
    assert pool.calls == [(7, ["мебель > диваны"])]
    assert result.products == 2
    assert result.skipped == 1
    assert result.filename.startswith("catalog-7-")

    ws = openpyxl.load_workbook(BytesIO(result.content))["Товары"]
    header = [cell.value for cell in ws[1]]
    category = header.index("Категория")
    assert sorted(row[category].value for row in ws.iter_rows(min_row=2)) == [
        "[#42] Мебель / Диваны", "Мебель/Диваны",
    ]


@pytest.mark.asyncio
async def test_export_refuses_too_large_catalog(monkeypatch):
    monkeypatch.setattr(catalog_export, "EXPORT_MAX_ROWS", 2)
    api = MagicMock()
    api.export_products_page = AsyncMock(return_value={
        "products": [_product(1)], "next_after_id": 1, "total": 3, "categories": {},
    })

    with pytest.raises(catalog_export.ExportTooLarge, match="3 товаров"):
        await catalog_export.export_catalog(
            _MappingsPool(), api, 7, category_ids=None, include_uncategorized=True
        )
    api.export_products_page.assert_awaited_once()


# ── ручка ───────────────────────────────────────────────────────────────────


def _client(api) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.db_pool = _MappingsPool()
    app.state.api_client = api
    return TestClient(app)


def test_export_route_returns_file():
    api = MagicMock()
    api.export_products_page = AsyncMock(return_value={
        "products": [_product(1)], "next_after_id": None, "total": 1, "categories": {},
    })

    response = _client(api).post(
        "/import/companies/7/export", json={"category_ids": None, "include_uncategorized": True}
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == catalog_export.XLSX_MEDIA_TYPE
    assert response.headers["x-export-products"] == "1"
    assert response.headers["x-export-skipped"] == "0"
    assert 'filename="catalog-7-' in response.headers["content-disposition"]
    assert response.content[:2] == b"PK"


def test_export_route_maps_too_large_and_api_errors(monkeypatch):
    monkeypatch.setattr(catalog_export, "EXPORT_MAX_ROWS", 0)
    api = MagicMock()
    api.export_products_page = AsyncMock(return_value={
        "products": [], "next_after_id": None, "total": 1, "categories": {},
    })
    response = _client(api).post("/import/companies/7/export", json={})
    assert response.status_code == 413
    assert "Выберите меньше категорий" in response.json()["detail"]

    api.export_products_page = AsyncMock(side_effect=RetriableError("down"))
    response = _client(api).post("/import/companies/7/export", json={})
    assert response.status_code == 502


# ── фото не изменились — задач на фото нет ──────────────────────────────────


def _photo_row(sku: str, *, publish: bool = True) -> ProductRow:
    from dataclasses import replace

    return replace(_row(sku), image_urls=("https://s3/a.jpg",), is_published=publish)


@pytest.mark.parametrize(("result", "publish", "tasks"), [
    # Выгрузка загружена обратно: фото те же, товар на витрине — делать нечего.
    ({"images_unchanged": True, "published": True}, True, 0),
    # Черновик, и публиковать не просят — тоже нечего.
    ({"images_unchanged": True, "published": False}, False, 0),
    # Черновик, который просят опубликовать: публикует шаг фото.
    ({"images_unchanged": True, "published": False}, True, 1),
    ({"images_unchanged": False, "published": True}, True, 1),
    # Старый api-server без поля — как раньше.
    ({"published": True}, True, 1),
])
def test_image_tasks_skip_settled_photos(result, publish, tasks):
    from catalog_importer.workers.pipeline.image_tasks import _flatten

    row = _photo_row("A", publish=publish)
    items = _flatten([row], {"A": {"status": "updated", "product_id": 5, **result}})

    assert len(items) == tasks


def test_payload_carries_photo_urls():
    payload = map_row_to_payload(_photo_row("A"), 5, "диваны")
    assert payload["image_urls"] == ["https://s3/a.jpg"]
    assert "image_urls" not in map_row_to_payload(_row("B"), 5, "диваны")
