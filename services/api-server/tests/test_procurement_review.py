import json
from unittest.mock import AsyncMock

import pytest

from app.services import procurement_categorizer as categorizer


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    monkeypatch.setattr(
        categorizer.catalog_cache, "get",
        AsyncMock(return_value=("6 | Мебель\n7 | Освещение", frozenset({6, 7}))),
    )


async def review(inputs, outputs):
    ask = AsyncMock(return_value=json.dumps({"positions": outputs}, ensure_ascii=False))
    return await categorizer.review_positions(None, inputs, ask=ask)


@pytest.mark.asyncio
async def test_mixed_furniture_and_light_split_despite_manual_category():
    result = await review(
        [{"text": "Шкафы; люстры и бра", "category_id": 6, "category_source": "designer"}],
        [
            {"source_index": 0, "text": "Шкафы", "category_id": 6},
            {"source_index": 0, "text": "Люстры", "category_id": 7},
            {"source_index": 0, "text": "Бра", "category_id": 7},
        ],
    )
    assert result == [
        {"text": "Шкафы", "category_id": 6},
        {"text": "Люстры", "category_id": 7},
        {"text": "Бра", "category_id": 7},
    ]


@pytest.mark.asyncio
async def test_manual_category_preserved_only_for_unchanged_atomic_item():
    result = await review(
        [{"text": "Шкаф", "category_id": 6, "category_source": "designer"}],
        [{"source_index": 0, "text": "Шкаф", "category_id": 7}],
    )
    assert result == [{"text": "Шкаф", "category_id": 6}]


@pytest.mark.asyncio
async def test_review_rejects_omitted_input_instead_of_publishing_partial_list():
    with pytest.raises(ValueError, match="потеряны"):
        await review(
            [{"text": "Шкаф"}, {"text": "Бра"}],
            [{"source_index": 0, "text": "Шкаф", "category_id": 6}],
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("outputs", [
    [],
    [{"source_index": True, "text": "Шкаф", "category_id": 6}],
    [{"source_index": -1, "text": "Шкаф", "category_id": 6}],
    [{"source_index": 0, "text": "x" * 501, "category_id": 6}],
    [{"source_index": 0, "text": "", "category_id": 6}],
    [{"source_index": 0, "text": f"Шкаф {i}", "category_id": 6} for i in range(31)],
])
async def test_invalid_review_never_truncates_or_silently_succeeds(outputs):
    with pytest.raises(ValueError):
        await review([{"text": "Шкаф"}], outputs)


@pytest.mark.asyncio
async def test_unknown_product_stays_visible_for_manual_category_choice():
    assert await review(
        [{"text": "Балки"}],
        [{"source_index": 0, "text": "Балки", "category_id": 999}],
    ) == [{"text": "Балки", "category_id": None}]


@pytest.mark.asyncio
async def test_same_text_in_different_original_positions_is_not_deduplicated():
    assert len(await review(
        [{"text": "Шкаф"}, {"text": "Шкаф"}],
        [{"source_index": i, "text": "Шкаф", "category_id": 6} for i in range(2)],
    )) == 2
