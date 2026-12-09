"""Выгрузка каталога компании в официальный шаблон.

Товары отдаёт api-server (`/internal/import/products/export`) страницами по id;
названия папок поставщика лежат здесь, в `category_mappings`. Файл собирается
в отдельном потоке: десять тысяч строк openpyxl пишет секунды, и цикл событий
всё это время стоял бы.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

import asyncpg

from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.importers.xlsx.export import build_export
from catalog_importer.importers.xlsx.template import MAX_PRODUCT_ROWS
from catalog_importer.services import category_mappings

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Столько же, сколько строк размечает пустой шаблон. Больше — файл собирается
# дольше таймаута запроса, и его неудобно открыть; такой каталог выгружают
# частями, по категориям.
EXPORT_MAX_ROWS = MAX_PRODUCT_ROWS
PAGE_SIZE = 1000


class ExportTooLarge(Exception):
    pass


@dataclass(frozen=True, slots=True)
class ExportResult:
    content: bytes
    filename: str
    # Сколько товаров в файле и сколько не попало (нет артикула — загрузить
    # такой товар обратно нечем).
    products: int
    skipped: int


async def export_catalog(
    pool: asyncpg.Pool,
    api: ApiServerClient,
    company_id: int,
    *,
    category_ids: list[int] | None,
    include_uncategorized: bool,
) -> ExportResult:
    products: list[dict] = []
    paths: dict[int, str] = {}
    after_id = 0
    while True:
        page = await api.export_products_page(
            company_id,
            category_ids=category_ids,
            include_uncategorized=include_uncategorized,
            after_id=after_id,
            limit=PAGE_SIZE,
        )
        total = page.get("total")
        if after_id == 0 and total is not None and total > EXPORT_MAX_ROWS:
            raise ExportTooLarge(
                f"В выгрузку попадает {total} товаров, а в один файл помещается "
                f"{EXPORT_MAX_ROWS}. Выберите меньше категорий."
            )
        products.extend(page.get("products") or ())
        paths.update({int(k): v for k, v in (page.get("categories") or {}).items()})
        next_after_id = page.get("next_after_id")
        if next_after_id is None:
            break
        if len(products) > EXPORT_MAX_ROWS:
            # Каталог вырос, пока его читали.
            raise ExportTooLarge(
                f"В выгрузку попадает больше {EXPORT_MAX_ROWS} товаров. "
                "Выберите меньше категорий."
            )
        after_id = next_after_id

    norms = sorted({p["source_category_norm"] for p in products if p.get("source_category_norm")})
    folders = await category_mappings.lookup_raw_paths(pool, company_id, norms)
    content = await asyncio.to_thread(build_export, products, folders=folders, paths=paths)
    skipped = sum(1 for p in products if not p.get("sku"))
    today = datetime.now(UTC).date().isoformat()
    return ExportResult(
        content=content,
        filename=f"catalog-{company_id}-{today}.xlsx",
        products=len(products) - skipped,
        skipped=skipped,
    )
