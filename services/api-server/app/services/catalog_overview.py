"""Обзор каталога и балл товара глазами админа.

Сверху чистые функции: SQL отдаёт строки по компаниям, а итоги ветки и
средние складываются здесь, чтобы правило «нет оценённых — нет среднего»
проверялось таблицей входов, без базы. Сервис ниже только ходит в репозиторий
и отказывает 404.
"""
from __future__ import annotations

from dataclasses import asdict

from app.exceptions import CategoryNotFound, ProductNotFound
from app.models.feed_products import ProductFacts
from app.repositories.catalog_overview import CatalogOverviewRepository
from app.repositories.feed_products import ProductFeedRepository
from app.services.feed.product_quality import (
    PRODUCT_ONE_IMAGE_POINTS,
    PRODUCT_QUALITY_MAXES,
    product_quality,
    text_source,
)

_GAP_KEYS = ("no_description", "few_images", "no_attributes", "no_brand", "no_price")


def _float_or_none(value) -> float | None:
    return None if value is None else float(value)


def _average(total, count: int) -> float | None:
    if not count or total is None:
        return None
    return round(float(total) / count, 2)


def build_overview(category: dict | None, rows: list[dict]) -> dict:
    companies: list[dict] = []
    total = rated = impressions = views = cart = 0
    quality_sum = 0.0
    gaps = dict.fromkeys(_GAP_KEYS, 0)

    for row in rows:
        company_rated = int(row["rated_products"])
        companies.append({
            "company_id": int(row["company_id"]),
            "name": row["name"],
            "products": int(row["products"]),
            "rated_products": company_rated,
            "quality_average": _average(row["quality_sum"], company_rated),
            "price_min": _float_or_none(row["price_min"]),
            "price_median": _float_or_none(row["price_median"]),
            "price_max": _float_or_none(row["price_max"]),
            "impressions_30d": int(row["impressions"]),
            "views_30d": int(row["views"]),
            "cart_30d": int(row["cart"]),
        })
        total += int(row["products"])
        rated += company_rated
        quality_sum += float(row["quality_sum"] or 0)
        impressions += int(row["impressions"])
        views += int(row["views"])
        cart += int(row["cart"])
        for key in _GAP_KEYS:
            gaps[key] += int(row[f"gap_{key}"])

    return {
        "category": category,
        "total_products": total,
        "rated_products": rated,
        "quality": {"average": _average(quality_sum, rated), "gaps": gaps},
        "attention_30d": {"impressions": impressions, "views": views, "cart": cart},
        "companies": companies,
    }


def breakdown_parts(breakdown: dict | None) -> list[dict]:
    if not breakdown:
        return []
    return [
        {"key": key, "points": float(breakdown.get(key) or 0), "max": maximum}
        for key, maximum in PRODUCT_QUALITY_MAXES.items()
    ]


def current_quality(facts: ProductFacts) -> dict:
    """Балл по карточке, как она лежит сейчас, и факты, из которых он вышел.

    Считает та же `product_quality`, что пишет балл в базу: экран, объясняющий
    число, не держит своей копии формулы. Факты отдаются целиком, чтобы причину
    («одно фото», «описание скрыто блоками») было видно на реальном товаре, а не
    выводить её обратно из очков.
    """
    result = product_quality(facts)
    return {
        "score": result.score,
        "version": result.version,
        "breakdown": breakdown_parts(result.breakdown),
        "facts": {**asdict(facts), "text_source": text_source(facts)},
    }


class CatalogOverviewService:
    def __init__(self, repo: CatalogOverviewRepository, facts_repo: ProductFeedRepository):
        self.repo = repo
        self.facts_repo = facts_repo

    async def overview(self, category_id: int | None) -> dict:
        category = None
        if category_id is not None:
            path = await self.repo.get_category_path(category_id)
            if path is None:
                raise CategoryNotFound(f"Категория {category_id} не найдена")
            category = {"id": category_id, "name": path[-1], "path": " → ".join(path)}
        rows = await self.repo.list_company_rows(category_id, PRODUCT_ONE_IMAGE_POINTS)
        return build_overview(category, rows)

    async def product_quality(self, product_id: int) -> dict:
        row = await self.repo.get_product_quality_row(product_id)
        # Факты читаются вторым запросом с теми же отсечками: товар, удалённый
        # между ними, — тот же 404, а не балл без причин.
        facts = await self.facts_repo.get_product_facts(product_id) if row is not None else None
        if row is None or facts is None:
            raise ProductNotFound(f"Товар {product_id} не найден")
        category = None
        if row["category_id"] is not None:
            branch = await self.repo.get_branch_quality(int(row["category_id"]))
            category = {
                "id": int(row["category_id"]),
                "name": row["category_name"],
                "average": None if branch["average"] is None else round(float(branch["average"]), 2),
                "rated_products": branch["rated_products"],
            }
        return {
            "score": row["score"] if row["rated"] else None,
            "updated_at": row["updated_at"],
            "version": row["version"] if row["rated"] else None,
            "breakdown": breakdown_parts(row["breakdown"]) if row["rated"] else [],
            "category": category,
            "current": current_quality(facts),
        }
