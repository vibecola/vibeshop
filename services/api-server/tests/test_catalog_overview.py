"""Обзор каталога: итоги из строк компаний и разбор балла товара.

Чистые функции, без базы: SQL отдаёт строки по компаниям, а всё, что из них
складывается (итоги ветки, средние, null вместо нуля), считается здесь.
"""
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.exceptions import ProductNotFound
from app.models.feed_products import ProductFacts
from app.services.catalog_overview import (
    CatalogOverviewService,
    breakdown_parts,
    build_overview,
    current_quality,
)
from app.services.feed.product_quality import (
    PRODUCT_ONE_IMAGE_POINTS,
    PRODUCT_QUALITY_MAXES,
    PRODUCT_QUALITY_VERSION,
    product_quality,
)


def _facts(**over) -> ProductFacts:
    base = dict(
        description_len=0, image_count=0, attribute_count=0, has_brand=False,
        about_len=0, equipment_len=0, warranty_len=0, extra_info_len=0, has_price=False,
    )
    return ProductFacts(**{**base, **over})


def _row(**over):
    base = {
        "company_id": 1, "name": "Альфа", "products": 10, "rated_products": 8,
        "quality_sum": 400.0, "price_min": 100.0, "price_median": 250.0, "price_max": 900.0,
        "impressions": 50, "views": 20, "cart": 3,
        "gap_no_description": 2, "gap_few_images": 4, "gap_no_attributes": 1,
        "gap_no_brand": 5, "gap_no_price": 0,
    }
    return {**base, **over}


def test_maxes_sum_to_hundred_and_follow_breakdown_order():
    facts = ProductFacts(
        description_len=0, image_count=0, attribute_count=0, has_brand=False,
        about_len=0, equipment_len=0, warranty_len=0, extra_info_len=0, has_price=False,
    )
    assert list(PRODUCT_QUALITY_MAXES) == list(product_quality(facts).breakdown)
    assert sum(PRODUCT_QUALITY_MAXES.values()) == 100.0


def test_one_image_threshold_is_what_one_photo_earns():
    facts = ProductFacts(
        description_len=0, image_count=1, attribute_count=0, has_brand=False,
        about_len=0, equipment_len=0, warranty_len=0, extra_info_len=0, has_price=False,
    )
    assert product_quality(facts).breakdown["images"] == PRODUCT_ONE_IMAGE_POINTS


def test_totals_add_up_across_companies():
    rows = [_row(), _row(company_id=2, name="Бета", products=5, rated_products=2, quality_sum=160.0,
                         impressions=10, views=4, cart=1, gap_no_description=1, gap_no_price=2)]
    result = build_overview({"id": 7, "name": "Ламинат", "path": "Полы → Ламинат"}, rows)
    assert result["category"] == {"id": 7, "name": "Ламинат", "path": "Полы → Ламинат"}
    assert result["total_products"] == 15
    assert result["rated_products"] == 10
    # Среднее ветки взвешено по оценённым товарам, а не среднее средних.
    assert result["quality"]["average"] == 56.0
    assert result["quality"]["gaps"] == {
        "no_description": 3, "few_images": 8, "no_attributes": 2, "no_brand": 10, "no_price": 2,
    }
    assert result["attention_30d"] == {"impressions": 60, "views": 24, "cart": 4}
    assert [c["company_id"] for c in result["companies"]] == [1, 2]
    assert result["companies"][0]["quality_average"] == 50.0
    assert result["companies"][1]["quality_average"] == 80.0


def test_no_rated_products_gives_null_average_not_zero():
    result = build_overview(None, [_row(rated_products=0, quality_sum=None)])
    assert result["quality"]["average"] is None
    assert result["companies"][0]["quality_average"] is None


def test_company_without_prices_keeps_nulls():
    result = build_overview(None, [_row(price_min=None, price_median=None, price_max=None)])
    company = result["companies"][0]
    assert (company["price_min"], company["price_median"], company["price_max"]) == (None, None, None)


def test_empty_branch():
    result = build_overview(None, [])
    assert result["total_products"] == 0
    assert result["rated_products"] == 0
    assert result["quality"]["average"] is None
    assert result["companies"] == []


def test_breakdown_parts_follow_maxes_order():
    parts = breakdown_parts({"price": 5.0, "images": 12.0, "brand": 0})
    assert [p["key"] for p in parts] == list(PRODUCT_QUALITY_MAXES)
    assert parts[0] == {"key": "images", "points": 12.0, "max": 30.0}
    # Отсутствующий в разборе ключ — ноль баллов из своего максимума.
    assert parts[1] == {"key": "description", "points": 0.0, "max": 30.0}


def test_breakdown_parts_empty_when_not_rated():
    assert breakdown_parts(None) == []
    assert breakdown_parts({}) == []


def test_current_quality_is_the_stored_formula_with_its_facts():
    facts = _facts(image_count=1, attribute_count=2, has_brand=True, has_price=True, description_len=520)
    current = current_quality(facts)

    assert current["score"] == product_quality(facts).score
    assert current["version"] == PRODUCT_QUALITY_VERSION
    assert [p["key"] for p in current["breakdown"]] == list(PRODUCT_QUALITY_MAXES)
    assert current["facts"]["image_count"] == 1
    assert current["facts"]["attribute_count"] == 2
    assert current["facts"]["description_len"] == 520
    assert current["facts"]["text_source"] == "description"


def test_current_quality_names_blocks_when_they_hide_description():
    # Комплектация заполнена — приложение прячет старое описание, и экран
    # обязан сказать, что засчитан текст «О товаре», а не 600 знаков описания.
    facts = _facts(description_len=600, equipment_len=80)
    current = current_quality(facts)

    assert current["facts"]["text_source"] == "blocks"
    description = next(p for p in current["breakdown"] if p["key"] == "description")
    assert description["points"] == 0.0


def _service(row, facts):
    repo = AsyncMock()
    repo.get_product_quality_row.return_value = row
    repo.get_branch_quality.return_value = {"average": 55.5678, "rated_products": 3}
    facts_repo = AsyncMock()
    facts_repo.get_product_facts.return_value = facts
    return CatalogOverviewService(repo, facts_repo)


def _quality_row(**over):
    base = {
        "category_id": 7, "category_name": "Ламинат", "rated": True, "score": 42.0,
        "breakdown": {"images": 12.0, "price": 5.0}, "version": 1, "updated_at": None,
    }
    return {**base, **over}


def test_product_quality_carries_stored_version_and_current_score():
    service = _service(_quality_row(), _facts(image_count=3, has_price=True))
    result = asyncio.run(service.product_quality(42))

    assert result["score"] == 42.0
    # Сохранён первой версией формулы — экран покажет, что балл посчитан старой.
    assert result["version"] == 1
    assert result["current"]["version"] == PRODUCT_QUALITY_VERSION
    assert result["current"]["score"] == product_quality(_facts(image_count=3, has_price=True)).score
    assert result["category"]["average"] == 55.57


def test_unrated_product_still_explains_current_card():
    service = _service(_quality_row(rated=False, score=0.0, breakdown={}, version=0), _facts(image_count=1))
    result = asyncio.run(service.product_quality(42))

    assert result["score"] is None
    assert result["version"] is None
    assert result["breakdown"] == []
    assert result["current"]["facts"]["image_count"] == 1


@pytest.mark.parametrize("row, facts", [(None, _facts()), (_quality_row(), None)])
def test_product_quality_404_when_row_or_facts_missing(row, facts):
    with pytest.raises(ProductNotFound):
        asyncio.run(_service(row, facts).product_quality(42))
