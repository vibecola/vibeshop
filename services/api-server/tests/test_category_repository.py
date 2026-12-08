
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.categories import CategoryRepository


@pytest.fixture
def mock_pool():
    pool = MagicMock()
    pool.fetch = AsyncMock()
    return pool

@pytest.mark.asyncio
async def test_get_filterable_attributes_returns_counts(mock_pool):
    repo = CategoryRepository(mock_pool)
    category_id = 1

    # Mock attributes query result
    mock_pool.fetch.side_effect = [
        # First call: attributes
        [
            {"id": 10, "name": "Color", "value_type": "color", "unit": None,
             "is_filterable": True, "filter_type": "checkbox"},
            {"id": 20, "name": "Size", "value_type": "text", "unit": None,
             "is_filterable": True, "filter_type": "range"},  # Changed to range
        ],
        # Second call: values with counts (only for non-range attributes)
        [
            {"id": 101, "attribute_id": 10, "display_value": "Red", "color_hex": "#FF0000",
             "numeric_value": None, "count": 5},
            {"id": 102, "attribute_id": 10, "display_value": "Blue", "color_hex": "#0000FF",
             "numeric_value": None, "count": 3},
            # Size values should NOT be fetched for range type
        ]
    ]

    result = await repo.get_filterable_attributes(category_id)

    assert len(result) == 2
    
    # Check Color attribute
    color_attr = next(a for a in result if a['id'] == 10)
    assert len(color_attr['values']) == 2
    
    red_val = next(v for v in color_attr['values'] if v['id'] == 101)
    assert red_val['count'] == 5
    
    blue_val = next(v for v in color_attr['values'] if v['id'] == 102)
    assert blue_val['count'] == 3

    # Check Size attribute (range type should have empty values)
    size_attr = next(a for a in result if a['id'] == 20)
    assert len(size_attr['values']) == 0

