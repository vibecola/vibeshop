import io
import re
import zipfile

import pytest

from catalog_importer.importers.xlsx.parser import parse_xlsx
from catalog_importer.importers.xlsx.product_row import ImportValidationError

HEADER = ["Артикул", "Название", "Цена"]


def test_parse_xlsx_v1_minimal(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", 1]],
        "Товары": [HEADER, ["A-1", "Стул", "100"]],
    })
    rows, errors = parse_xlsx(path)
    assert errors == []
    assert len(rows) == 1
    assert rows[0].sku == "A-1"


def test_parse_xlsx_raises_when_products_sheet_missing(build_xlsx):
    path = build_xlsx({"Инструкция": [["Версия шаблона:", 1]]})
    with pytest.raises(ImportValidationError, match="Товары"):
        parse_xlsx(path)


def test_parse_xlsx_raises_when_no_version(build_xlsx):
    path = build_xlsx({"Товары": [HEADER, ["A-1", "Стул", "100"]]})
    with pytest.raises(ImportValidationError, match="Инструкция"):
        parse_xlsx(path)


def test_parse_xlsx_passes_through_row_errors(build_xlsx):
    path = build_xlsx({
        "Инструкция": [["Версия шаблона:", 1]],
        "Товары": [HEADER, ["A-1", "Стул", "abc"]],
    })
    rows, errors = parse_xlsx(path)
    assert rows == []
    assert any("Цена" in str(e) for e in errors)


def _strip_dimension(path):
    """Убрать `<dimension>` из листов, как это делает выгрузка Google Таблиц."""
    src = path.read_bytes()
    out = path.with_name("no-dimension.xlsx")
    with zipfile.ZipFile(io.BytesIO(src)) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith("xl/worksheets/"):
                data = re.sub(rb"<dimension[^>]*/>", b"", data)
            zout.writestr(item, data)
    return out


def test_parse_xlsx_without_dimension(build_xlsx):
    # Без `<dimension>` в read_only-режиме max_row у листа — None.
    path = _strip_dimension(build_xlsx({
        "Инструкция": [["Версия шаблона:", 1.0]],
        "Товары": [HEADER, ["A-1", "Стул", "100"]],
    }))
    rows, errors = parse_xlsx(path)
    assert errors == []
    assert [r.sku for r in rows] == ["A-1"]
