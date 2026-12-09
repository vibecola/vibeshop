from decimal import Decimal

import openpyxl

from catalog_importer.importers.xlsx.v1.products_sheet import parse


def _ws(build_xlsx, rows):
    path = build_xlsx({"Товары": rows})
    wb = openpyxl.load_workbook(path, data_only=True)
    return wb["Товары"]


PHOTO_HEADERS = [f"Фото {i}" for i in range(1, 9)]

HEADER = [
    "Артикул",
    "Артикул модели",
    "Название",
    "Категория",
    "Бренд",
    "Цена",
    "Старая цена",
    "Остаток",
    "Ед. измерения",
    *PHOTO_HEADERS,
    "Товар на заказ",
    "Опубликовать",
    "О товаре",
    "Комплектация",
    "Гарантия",
    "Дополнительная информация",
    "Описание",
]


def _row(**values):
    row = [None] * len(HEADER)
    for header, value in values.items():
        row[HEADER.index(header)] = value
    return row


def test_parse_minimal_row(build_xlsx):
    ws = _ws(
        build_xlsx,
        [HEADER, _row(Артикул="A-1", Название="Стул", Цена="100")],
    )
    rows, errors = parse(ws)
    assert errors == []
    assert len(rows) == 1
    r = rows[0]
    assert r.row_number == 2
    assert r.sku == "A-1"
    assert r.name == "Стул"
    assert r.price == Decimal("100")
    assert r.old_price is None
    assert r.quantity is None
    assert r.unit is None
    assert r.group_key is None
    assert r.category_source is None
    assert r.brand is None
    assert r.image_urls == ()
    assert r.about_product is None
    assert r.equipment is None
    assert r.warranty is None
    assert r.extra_info is None
    assert r.description is None
    assert r.is_published is True  # default True для пустой ячейки
    assert r.is_custom is False  # default False для пустой ячейки
    assert r.characteristics == ()


def test_parse_full_row(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER + ["Цвет", "Размер"],
            _row(
                Артикул="A-1",
                **{
                    "Артикул модели": "MOD-1",
                    "Название": "Стул",
                    "Категория": "Мебель/Стулья",
                    "Бренд": "IKEA",
                    "Цена": "4500,50",
                    "Старая цена": "5000",
                    "Остаток": "0",
                    "Ед. измерения": "шт",
                    "Фото 1": "https://example.com/1.jpg",
                    "Фото 3": "https://example.com/3.jpg",
                    "Товар на заказ": "да",
                    "Опубликовать": "нет",
                    "О товаре": "О товаре",
                    "Комплектация": "Комплект",
                    "Гарантия": "1 год",
                    "Дополнительная информация": "Доп",
                    "Описание": "Описание",
                },
            )
            + ["Красный", "XL"],
        ],
    )
    rows, errors = parse(ws)
    assert errors == []
    r = rows[0]
    assert r.sku == "A-1"
    assert r.group_key == "MOD-1"
    assert r.category_source == "Мебель > Стулья"
    assert r.brand == "IKEA"
    assert r.price == Decimal("4500.50")
    assert r.old_price == Decimal("5000")
    assert r.quantity == Decimal("0")
    assert r.unit == "шт"
    assert r.image_urls == (
        "https://example.com/1.jpg",
        "https://example.com/3.jpg",
    )
    assert r.is_custom is True
    assert r.is_published is False
    assert r.about_product == "О товаре"
    assert r.equipment == "Комплект"
    assert r.warranty == "1 год"
    assert r.extra_info == "Доп"
    assert r.description == "Описание"
    assert {c.name: c.value for c in r.characteristics} == {
        "Цвет": "Красный",
        "Размер": "XL",
    }


def test_parse_skips_blank_rows(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Артикул="A-1", Название="Стул", Цена="100"),
            [None] * len(HEADER),
            _row(Артикул="A-2", Название="Стол", Цена="200"),
        ],
    )
    rows, errors = parse(ws)
    assert errors == []
    assert [r.sku for r in rows] == ["A-1", "A-2"]


def test_parse_empty_characteristic_cell_skipped(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER + ["Цвет", "Размер"],
            _row(Артикул="A-1", Название="Стул", Цена="100") + ["Красный", None],
        ],
    )
    rows, errors = parse(ws)
    assert errors == []
    assert [c.name for c in rows[0].characteristics] == ["Цвет"]


def test_parse_marks_changed_group_characteristic_as_axis(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER + ["Размер", "Вес"],
            _row(
                Артикул="A-1",
                **{"Артикул модели": "MODEL-1", "Название": "Стул S", "Цена": "100"},
            )
            + ["S", "1 кг"],
            _row(
                Артикул="A-2",
                **{"Артикул модели": "MODEL-1", "Название": "Стул M", "Цена": "100"},
            )
            + ["M", "1.2 кг"],
        ],
    )

    rows, errors = parse(ws)

    assert errors == []
    chars = {c.name: c for c in rows[0].characteristics}
    assert chars["Размер"].is_axis is True
    assert chars["Вес"].is_axis is False


def test_parse_respects_axis_header_overrides(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER + ["Материал*", "Размер!"],
            _row(
                Артикул="A-1",
                **{"Артикул модели": "MODEL-1", "Название": "Стул S", "Цена": "100"},
            )
            + ["Дуб", "S"],
            _row(
                Артикул="A-2",
                **{"Артикул модели": "MODEL-1", "Название": "Стул M", "Цена": "100"},
            )
            + ["Дуб", "M"],
        ],
    )

    rows, errors = parse(ws)

    assert errors == []
    chars = {c.name: c for c in rows[0].characteristics}
    assert set(chars) == {"Материал", "Размер"}
    assert chars["Материал"].is_axis is True
    assert chars["Размер"].is_axis is False


def test_parse_row_error_empty_sku(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Название="Стул", Цена="100"),
        ],
    )
    rows, errors = parse(ws)
    assert rows == []
    assert any("Артикул" in str(e) and "2" in str(e) for e in errors)


def test_parse_row_error_empty_name(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Артикул="A-1", Цена="100"),
        ],
    )
    rows, errors = parse(ws)
    assert rows == []
    assert any("Название" in str(e) for e in errors)


def test_parse_row_error_invalid_price(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Артикул="A-1", Название="Стул", Цена="abc"),
        ],
    )
    rows, errors = parse(ws)
    assert rows == []
    assert any("Цена" in str(e) for e in errors)


def test_parse_row_error_negative_stock(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Артикул="A-1", Название="Стул", Цена="100", Остаток="-1"),
        ],
    )
    rows, errors = parse(ws)
    assert rows == []
    assert any("Остаток" in str(e) for e in errors)


def test_parse_row_error_invalid_yesno(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(
                Артикул="A-1",
                Название="Стул",
                Цена="100",
                **{"Товар на заказ": "может быть"},
            ),
        ],
    )
    rows, errors = parse(ws)
    assert rows == []
    assert any("Товар на заказ" in str(e) for e in errors)


def test_parse_row_error_duplicate_sku(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Артикул="A-1", Название="Стул", Цена="100"),
            _row(Артикул="A-1", Название="Стол", Цена="200"),
        ],
    )
    rows, errors = parse(ws)
    assert len(rows) == 1
    assert rows[0].name == "Стул"  # первая остаётся
    assert any("дубл" in str(e).lower() and "A-1" in str(e) for e in errors)


def test_parse_row_collects_multiple_errors(build_xlsx):
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Цена="abc"),
        ],
    )
    rows, errors = parse(ws)
    assert rows == []
    # одна строка → одна ошибка с агрегированными причинами
    assert len(errors) == 1
    assert "Артикул" in str(errors[0])
    assert "Название" in str(errors[0])
    assert "Цена" in str(errors[0])


# --- Коды причин (NEC-548) -------------------------------------------------


def test_row_with_several_problems_is_coded_row_invalid(build_xlsx):
    """Шаблон отдаёт одну ошибку на строку: назвать одно виноватое поле нечем."""
    ws = _ws(build_xlsx, [HEADER, _row(Цена="abc")])
    _, [issue] = parse(ws)
    assert issue.code == "row_invalid"


def test_duplicate_sku_is_coded_sku_duplicate(build_xlsx):
    """Своя беда и свой выход: развести два товара по разным артикулам."""
    ws = _ws(
        build_xlsx,
        [
            HEADER,
            _row(Артикул="A-1", Название="Стул", Цена="100"),
            _row(Артикул="A-1", Название="Стол", Цена="200"),
        ],
    )
    _, [issue] = parse(ws)
    assert issue.code == "sku_duplicate"
