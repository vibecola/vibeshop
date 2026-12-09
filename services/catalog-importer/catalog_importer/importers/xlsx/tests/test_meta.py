import openpyxl
import pytest

from catalog_importer.importers.xlsx.meta import (
    SUPPORTED_VERSIONS,
    read_version,
)
from catalog_importer.importers.xlsx.product_row import ImportValidationError


def _open(path):
    return openpyxl.load_workbook(path, read_only=False, data_only=True)


def test_read_version_returns_int_when_anchor_present(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", 1]],
        "Товары": [["Артикул"]],
    })
    assert read_version(_open(path)) == 1


def test_read_version_finds_anchor_in_lower_rows(build_xlsx):
    path = build_xlsx({
        "Инструкция": [
            ["Заголовок"],
            [None],
            ["Версия шаблона:", 1],
        ],
        "Товары": [["Артикул"]],
    })
    assert read_version(_open(path)) == 1


def test_read_version_raises_when_instruction_sheet_missing(build_xlsx):
    path = build_xlsx({"Товары": [["Артикул"]]})
    with pytest.raises(ImportValidationError, match="Инструкция"):
        read_version(_open(path))


def test_read_version_raises_when_anchor_missing(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["просто текст"]],
        "Товары": [["Артикул"]],
    })
    with pytest.raises(ImportValidationError, match="официальный шаблон"):
        read_version(_open(path))


def test_read_version_raises_when_value_not_int(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", "abc"]],
        "Товары": [["Артикул"]],
    })
    with pytest.raises(ImportValidationError, match="Версия"):
        read_version(_open(path))


@pytest.mark.parametrize("raw", [1.0, 1.7])
def test_read_version_truncates_float(build_xlsx, raw):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", raw]],
        "Товары": [["Артикул"]],
    })
    assert read_version(_open(path)) == 1


def test_read_version_float_unsupported_reports_int(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", 2.0]],
        "Товары": [["Артикул"]],
    })
    with pytest.raises(ImportValidationError, match="Версия шаблона 2 не поддерживается"):
        read_version(_open(path))


def test_read_version_raises_when_version_unsupported(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", 999]],
        "Товары": [["Артикул"]],
    })
    with pytest.raises(ImportValidationError, match="не поддерживается"):
        read_version(_open(path))


def test_supported_versions_contains_v1():
    assert 1 in SUPPORTED_VERSIONS
