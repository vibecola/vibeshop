from decimal import Decimal
from pathlib import Path

import pytest

from catalog_importer.importers.mtmltd import parse_mtmltd_txt, read_product_collection_ids
from catalog_importer.importers.xlsx.product_row import ImportValidationError

_ENCODING = "cp1251"


def _write(tmp_path: Path, text: str, *, name: str = "feed.txt") -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode(_ENCODING))
    return path


def test_rejects_wrong_extension(tmp_path: Path) -> None:
    path = _write(tmp_path, "##Элемент коллекции\n", name="feed.xml")
    with pytest.raises(ImportValidationError, match="mtmltd"):
        parse_mtmltd_txt(path)


def test_empty_products_section_returns_no_rows(tmp_path: Path) -> None:
    path = _write(tmp_path, "##Элемент коллекции\n##Коллекция\n")
    rows, errors = parse_mtmltd_txt(path)
    assert rows == []
    assert errors == []


def _row(*fields: str) -> str:
    return ",".join(fields)


_SAMPLE = "\n".join(
    [
        "##Справочник производителей",
        "90001,ТестПроизводитель",
        "##Справочник стран",
        "005,Россия",
        "##Справочник назначений",
        "80001,Для стен",
        "80002,Для пола",
        "##Справочник стилей",
        "80002,СтильБ",
        "81001,Лофт",
        "81002,Классика",
        "81003,Ретро",
        "##Справочник цветовая гамма",
        "82001,Белый",
        "82002,Серый",
        "##Справочник структура поверхности",
        "83001,Матовая",
        "83002,",
        "83003,Глянцевая",
        "##Справочник размеров",
        "84001,60x60",
        "##Справочник тематик",
        "1,Абстракция",
        "##Элемент коллекции",
        _row(
            "1001",
            "Тестовый товар со скидкой",
            "9001",
            "80001;81001;81002;80002;81003",
            "82001;82002;",
            "83001;83002;83003;;",
            "84001",
            "2000",
            "м2",
            "1000",
            "м2",
            "1",
            "5",
            "",
            "2",
            "",
        ),
        "##Коллекция",
        "9001,ТестКоллекция,90001,005,,,01.01.24",
        "",
    ]
)


def test_happy_path_row_with_discount(tmp_path: Path) -> None:
    path = _write(tmp_path, _SAMPLE)
    rows, errors = parse_mtmltd_txt(path)

    assert errors == []
    assert len(rows) == 1
    row = rows[0]

    assert row.sku == "1001"
    assert row.name == "Тестовый товар со скидкой"
    assert row.price == Decimal("1000")
    assert row.old_price == Decimal("2000")
    assert row.unit == "м2"
    assert row.quantity == Decimal("7")  # 5 (склад) + 2 (Краснодар)
    assert row.brand == "ТестПроизводитель"
    assert row.category_source == "Керамическая плитка"
    assert row.image_urls == ()
    assert row.is_published is True
    assert row.is_custom is False
    assert row.group_key == "9001"  # collection_id

    characteristics = {c.name: c.value for c in row.characteristics}
    assert characteristics["Коллекция"] == "ТестКоллекция"
    assert characteristics["Производитель"] == "ТестПроизводитель"
    assert characteristics["Страна производства"] == "Россия"
    assert characteristics["Назначение"] == "Для стен/Для пола"
    # Позиция 3 (80002, "предпоследний") исключена из подбора стиля,
    # хотя сама по себе валидна как id стиля ("СтильБ") — иначе тест бы упал.
    assert characteristics["Стиль"] == "Лофт/Классика/Ретро"
    assert characteristics["Цвет"] == "Белый/Серый"
    # 83002 задан в справочнике без имени — мягко пропускается.
    assert characteristics["Структура поверхности"] == "Матовая/Глянцевая"
    assert characteristics["Размер"] == "60x60"


def test_row_without_discount_has_no_old_price(tmp_path: Path) -> None:
    lines = _SAMPLE.splitlines()
    insert_at = lines.index("##Коллекция")
    lines.insert(
        insert_at,
        _row(
            "1002",
            "Товар без скидки",
            "9001",
            "",
            "",
            "",
            "84001",
            "1500",
            "м2",
            "",
            "м2",
            "1",
            "0",
            "",
            "0",
            "",
        ),
    )
    path = _write(tmp_path, "\n".join(lines))

    rows, errors = parse_mtmltd_txt(path)

    assert errors == []
    row = next(r for r in rows if r.sku == "1002")
    assert row.price == Decimal("1500")
    assert row.old_price is None
    assert row.quantity == Decimal("0")
    characteristics = {c.name for c in row.characteristics}
    assert "Назначение" not in characteristics
    assert "Стиль" not in characteristics
    assert "Цвет" not in characteristics
    assert "Структура поверхности" not in characteristics
    assert "Размер" in characteristics  # не зависит от полей 3/4/5


def test_row_with_missing_collection_still_creates_product(tmp_path: Path) -> None:
    lines = _SAMPLE.splitlines()
    insert_at = lines.index("##Коллекция")
    lines.insert(
        insert_at,
        _row(
            "1003",
            "Товар без коллекции",
            "9999",
            "",
            "",
            "",
            "84001",
            "1200",
            "м2",
            "",
            "м2",
            "0",
            "3",
            "",
            "0",
            "",
        ),
    )
    path = _write(tmp_path, "\n".join(lines))

    rows, errors = parse_mtmltd_txt(path)

    row = next(r for r in rows if r.sku == "1003")
    assert row.brand is None
    assert row.price == Decimal("1200")
    assert row.group_key == "9999"  # collection_id passed even if not found
    assert not any(c.name == "Коллекция" for c in row.characteristics)
    assert any("не найдена в справочнике" in str(e) for e in errors)


def test_malformed_row_is_skipped_with_error(tmp_path: Path) -> None:
    lines = _SAMPLE.splitlines()
    products_at = lines.index("##Элемент коллекции")
    lines.insert(products_at + 1, "9999,битая строка,мало,полей")
    path = _write(tmp_path, "\n".join(lines))

    rows, errors = parse_mtmltd_txt(path)

    assert all(r.sku != "9999" for r in rows)
    assert any("ожидалось 16 полей" in str(e) for e in errors)


def test_read_product_collection_ids(tmp_path: Path) -> None:
    path = _write(tmp_path, _SAMPLE)
    assert read_product_collection_ids(path) == {"1001": "9001"}


# --- Коды причин (NEC-548) -------------------------------------------------


def test_malformed_row_is_coded_row_invalid(tmp_path: Path) -> None:
    """Битая строка не разбирается на поля, и назвать одну виноватую нечем."""
    lines = _SAMPLE.splitlines()
    products_at = lines.index("##Элемент коллекции")
    lines.insert(products_at + 1, "9999,битая строка,мало,полей")
    _, errors = parse_mtmltd_txt(_write(tmp_path, "\n".join(lines)))
    assert "row_invalid" in {e.code for e in errors}


def test_unknown_collection_is_coded_reference_missing(tmp_path: Path) -> None:
    """Своя беда и свой выход: у нас нет половины справочника поставщика."""
    lines = _SAMPLE.splitlines()
    products_at = lines.index("##Элемент коллекции")
    lines.insert(
        products_at + 1,
        _row("1003", "Плитка", "9999", "", "", "", "", "", "1200", "", "", "", "3", "", "0", ""),
    )
    _, errors = parse_mtmltd_txt(_write(tmp_path, "\n".join(lines)))
    assert "reference_missing" in {e.code for e in errors}
