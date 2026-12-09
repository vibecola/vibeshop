from decimal import Decimal

from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.workers.pipeline.categories import (
    PENDING_SAMPLE_LIMIT,
    PENDING_SAMPLE_NAME_MAX,
    resolve_row_categories,
)


class _NoMappingsPool:
    """Пул, в котором у компании нет ни одного сопоставленного пути."""

    async def fetch(self, *args, **kwargs):
        return []


def _row(name: str, category: str | None = "Прочее > Разное") -> ProductRow:
    return ProductRow(
        row_number=2,
        sku=f"sku-{name}",
        name=name,
        price=Decimal("100"),
        old_price=None,
        quantity=None,
        unit=None,
        group_key=None,
        category_source=category,
        brand=None,
        image_urls=(),
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=False,
        characteristics=(),
    )


async def test_collects_sample_names_per_pending_path():
    rows = [_row("Стул"), _row("Стол"), _row("Кресло", "Мебель > Кресла")]
    resolution = await resolve_row_categories(_NoMappingsPool(), 1, rows)

    assert resolution.pending_samples["прочее > разное"] == ["Стул", "Стол"]
    assert resolution.pending_samples["мебель > кресла"] == ["Кресло"]


async def test_sample_names_are_capped_and_deduplicated():
    rows = [_row("Диван") for _ in range(3)]
    rows += [_row(f"Стул {i}") for i in range(PENDING_SAMPLE_LIMIT + 5)]
    resolution = await resolve_row_categories(_NoMappingsPool(), 1, rows)

    samples = resolution.pending_samples["прочее > разное"]
    assert len(samples) == PENDING_SAMPLE_LIMIT
    assert samples[0] == "Диван"
    assert len(set(samples)) == len(samples)


async def test_long_sample_name_is_trimmed():
    resolution = await resolve_row_categories(_NoMappingsPool(), 1, [_row("Ш" * 500)])

    assert resolution.pending_samples["прочее > разное"] == ["Ш" * PENDING_SAMPLE_NAME_MAX]


async def test_blank_names_do_not_become_samples():
    resolution = await resolve_row_categories(_NoMappingsPool(), 1, [_row("   ")])

    assert resolution.pending_samples["прочее > разное"] == []
