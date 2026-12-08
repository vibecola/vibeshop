from scripts.prefix_company_product_names import _build_renames, _has_prefix


def test_has_prefix_is_case_insensitive_and_requires_word_boundary():
    assert _has_prefix("Керамогранит Товар", "Керамогранит")
    assert _has_prefix("  кЕрАмОгРаНиТ товар", "Керамогранит")
    assert not _has_prefix("Керамогранитный товар", "Керамогранит")


def test_build_renames_skips_existing_prefix():
    rows = [
        {"id": 1, "name": "Керамогранит Первый"},
        {"id": 2, "name": "Второй"},
    ]

    renames = _build_renames(rows, "Керамогранит")

    assert len(renames) == 1
    assert renames[0].product_id == 2
    assert renames[0].new_name == "Керамогранит Второй"
