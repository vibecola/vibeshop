from catalog_importer.importers.common.category_path import (
    PATH_SEP,
    build_raw_path,
    normalize_path,
    slash_path_to_raw,
    slash_to_segments,
)


def test_normalize_case_folding():
    assert normalize_path("Мебель > Угловые Диваны") == "мебель > угловые диваны"


def test_normalize_whitespace_collapse():
    assert normalize_path("Мебель  >  Угловые   Диваны ") == "мебель > угловые диваны"


def test_normalize_path_sep_round_trip():
    raw = build_raw_path(["Мебель", "Диваны", "Угловые диваны"])
    assert raw == "Мебель > Диваны > Угловые диваны"
    assert normalize_path(raw) == "мебель > диваны > угловые диваны"


def test_normalize_slash_inside_segment_preserved():
    # "/" не является разделителем — только PATH_SEP режет путь.
    assert normalize_path("Краски/Лаки > Эмали") == "краски/лаки > эмали"


def test_normalize_empty_and_blank():
    assert normalize_path("") == ""
    assert normalize_path("   ") == ""
    assert normalize_path(f"Мебель{PATH_SEP}{PATH_SEP}Диваны") == "мебель > диваны"


def test_normalize_drops_blank_segments_edges():
    assert normalize_path(" > Мебель > ") == "мебель"


def test_build_raw_path_drops_empties():
    assert build_raw_path(["Мебель", "  ", "", "Диваны"]) == "Мебель > Диваны"


def test_build_raw_path_strips_segments():
    assert build_raw_path([" Мебель ", " Диваны "]) == "Мебель > Диваны"


def test_build_raw_path_empty():
    assert build_raw_path([]) == ""


def test_slash_to_segments():
    assert slash_to_segments("a/b/c") == ["a", "b", "c"]
    assert slash_to_segments(" Мебель / Диваны ") == ["Мебель", "Диваны"]
    assert slash_to_segments("//a//b//") == ["a", "b"]
    assert slash_to_segments("") == []


def test_slash_path_to_raw_converts_separator():
    # xlsx/legacy/lighttech emit "/"-paths → канонический PATH_SEP-путь.
    assert slash_path_to_raw("Мебель/Стулья") == "Мебель > Стулья"
    assert slash_path_to_raw(" Мебель / Диваны / Угловые ") == ("Мебель > Диваны > Угловые")


def test_slash_path_to_raw_single_segment_round_trips():
    assert slash_path_to_raw("Мебель") == "Мебель"


def test_slash_path_to_raw_empty_is_none():
    assert slash_path_to_raw(None) is None
    assert slash_path_to_raw("") is None
    assert slash_path_to_raw("   ") is None
    assert slash_path_to_raw("///") is None


def test_slash_path_to_raw_coerces_non_str():
    # openpyxl отдаёт числовые ячейки как int/float — coercion, а не краш.
    assert slash_path_to_raw(2024) == "2024"
    assert slash_path_to_raw(3.5) == "3.5"
