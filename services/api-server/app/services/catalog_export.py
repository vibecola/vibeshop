"""Выгрузка каталога компании в официальный шаблон импорта.

Файл собирает catalog-importer (`POST /import/companies/{id}/export`): там живёт
шаблон и названия папок поставщика (`catalog_import.category_mappings`), к
которым у api-server нет доступа. Здесь — права, проверка выбора и строки
товаров, которые импортёр забирает постранично.
"""

from fastapi import HTTPException, status

from app.models.catalog_export import (
    ExportCategoryCount,
    ExportOverviewResponse,
    ExportPageRequest,
    ExportPageResponse,
    ExportProduct,
)
from app.repositories.catalog_export import CatalogExportRepository
from app.repositories.categories import CategoryRepository
from app.utils.category_paths import category_paths


class CatalogExportService:
    def __init__(self, repo: CatalogExportRepository, category_repo: CategoryRepository):
        self.repo = repo
        self.category_repo = category_repo

    async def _paths(self) -> tuple[dict[int, str], dict[int, bool]]:
        # Не только проверенные: у товара может стоять категория, которую ещё
        # модерируют, и её путь в файле нужен так же.
        rows = await self.category_repo.get_all(verified_only=False)
        return category_paths(rows), {row["id"]: bool(row["is_verified"]) for row in rows}

    async def check_scope(self, category_ids: list[int] | None) -> None:
        """400 на незнакомые id: пустой файл вместо ошибки выглядел бы как «товаров нет»."""
        if not category_ids:
            return
        paths, _ = await self._paths()
        unknown = sorted({cid for cid in category_ids if cid not in paths})
        if unknown:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Категории не найдены: {', '.join(map(str, unknown))}.",
            )

    async def overview(self, company_id: int) -> ExportOverviewResponse:
        counts = await self.repo.category_counts(company_id)
        paths, verified = await self._paths()
        categories = [
            ExportCategoryCount(
                id=cid,
                path=paths.get(cid, f"Категория №{cid}"),
                products=products,
                without_sku=without_sku,
                is_verified=verified.get(cid, False),
            )
            for cid, (products, without_sku) in counts.items()
            if cid is not None
        ]
        categories.sort(key=lambda item: item.path)
        uncategorized, uncategorized_without_sku = counts.get(None, (0, 0))
        return ExportOverviewResponse(
            total=sum(products for products, _ in counts.values()),
            uncategorized=uncategorized,
            without_sku=sum(without_sku for _, without_sku in counts.values()),
            uncategorized_without_sku=uncategorized_without_sku,
            categories=categories,
        )

    async def page(self, body: ExportPageRequest) -> ExportPageResponse:
        # Пустой список — «ни одной категории», а не «все»: иначе снятые в
        # интерфейсе галочки выгрузили бы весь каталог.
        rows = await self.repo.page(
            body.company_id,
            body.category_ids,
            body.include_uncategorized,
            body.after_id,
            body.limit,
        )
        total = None
        if body.after_id == 0:
            total = await self.repo.count(
                body.company_id, body.category_ids, body.include_uncategorized
            )
        paths, _ = await self._paths()
        used = {row["category_id"] for row in rows if row["category_id"] is not None}
        return ExportPageResponse(
            products=[ExportProduct(**row) for row in rows],
            next_after_id=rows[-1]["id"] if len(rows) == body.limit else None,
            total=total,
            categories={cid: paths.get(cid, f"Категория №{cid}") for cid in used},
        )
