import json
from decimal import Decimal
from pathlib import Path

import pytest

from catalog_importer.importers.registry import get_import_parser
from catalog_importer.importers.tilda.parser import parse_tilda
from catalog_importer.importers.xlsx.product_row import ImportValidationError

_FIXTURES = Path(__file__).parent / "fixtures"


def _rows():
    rows, errors = parse_tilda(_FIXTURES / "sample.json")
    return {row.sku: row for row in rows}, errors


def test_parses_simple_product():
    rows, errors = _rows()
    row = rows["EXT-111"]

    # sku пуст у товара и у edition — откат на externalid
    assert row.name == "Панель простая"
    assert row.price == Decimal("7500.0000")
    assert row.old_price == Decimal("9000")
    assert row.quantity == Decimal("4")
    assert row.unit == "шт"
    assert row.extra_info == "Короткое описание"
    assert row.group_key is None
    assert "html" in row.description
    assert "<b>" not in row.description
    # ошибка только по товару с пустым title
    assert len(errors) == 1


def test_category_from_parts_tree():
    rows, _ = _rows()
    assert rows["EXT-111"].category_source == "Каталог > Панели"
    assert rows["PANEL-222-2221"].category_source == "Каталог"


def test_gallery_and_edition_image():
    rows, _ = _rows()
    assert rows["EXT-111"].image_urls == (
        "https://cdn.example.com/a.jpg",
        "https://cdn.example.com/b.jpg",
    )
    # картинка варианта идёт первой, галерея товара следом
    assert rows["PANEL-222-2221"].image_urls == (
        "https://cdn.example.com/white.jpg",
        "https://cdn.example.com/base.jpg",
    )


def test_pack_fields_become_characteristics():
    rows, _ = _rows()
    chars = {c.name: c.value for c in rows["EXT-111"].characteristics}
    assert chars["Материал"] == "Бамбук"
    assert chars["Метка"] == "Хит"
    assert chars["Длина, мм"] == "1022"
    assert chars["Ширина, мм"] == "3000"
    assert chars["Вес, кг"] == "12.5"
    # pack_z = 0 — «не заполнено», характеристики быть не должно
    assert "Высота, мм" not in chars


def test_editions_become_grouped_rows_with_axes():
    """Свои sku у editions заданы не у всех, значит варианты они не различают —
    берём схему «артикул карточки + uid варианта», иначе варианты схлопнулись бы
    в один SKU и api-server оставил бы только последний."""
    rows, _ = _rows()
    white = rows["PANEL-222-2221"]
    black = rows["PANEL-222-2222"]

    assert white.group_key == black.group_key == "222"
    # своя цена варианта
    assert white.price == Decimal("1100")
    assert white.old_price == Decimal("1300")
    assert white.quantity == Decimal("7")
    # пустые поля варианта — откат на карточку
    assert black.price == Decimal("1000")
    assert black.old_price is None

    axes = {c.name: c.value for c in white.characteristics if c.is_axis}
    assert axes == {"Цвет": "Белый"}
    assert {c.name for c in white.characteristics if not c.is_axis} == {"Материал"}


def test_empty_title_is_reported_not_raised():
    rows, errors = _rows()
    assert not any(row.name == "" for row in rows.values())
    assert any(e.code == "name_missing" for e in errors)
    assert any("пустой title" in str(e) for e in errors)


def test_registry_uses_tilda_parser():
    parser = get_import_parser("tilda")
    rows, _ = parser.parse_file(_FIXTURES / "sample.json")
    assert len(rows) == 3
    assert parser.download_suffix == ".json"


def test_rejects_non_json_suffix(tmp_path):
    path = tmp_path / "feed.yml"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ImportValidationError):
        parse_tilda(path)


def test_rejects_broken_json(tmp_path):
    path = tmp_path / "feed.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ImportValidationError):
        parse_tilda(path)


def test_rejects_payload_without_products(tmp_path):
    path = tmp_path / "feed.json"
    path.write_text(json.dumps({"total": 0}), encoding="utf-8")
    with pytest.raises(ImportValidationError):
        parse_tilda(path)


def test_own_edition_skus_used_when_they_distinguish_variants(tmp_path):
    """Если у КАЖДОГО варианта свой уникальный sku — берём их как есть."""
    payload = {
        "parts": [],
        "products": [
            {
                "uid": 900,
                "title": "Панель",
                "sku": "P-900",
                "price": "100",
                "editions": [
                    {"uid": 1, "sku": "P-900-W", "options": [{"title": "Цвет", "value": "Белый"}]},
                    {"uid": 2, "sku": "P-900-B", "options": [{"title": "Цвет", "value": "Чёрный"}]},
                ],
            }
        ],
    }
    path = tmp_path / "feed.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    rows, _ = parse_tilda(path)
    assert {row.sku for row in rows} == {"P-900-W", "P-900-B"}


def test_duplicate_edition_skus_fall_back_to_suffix(tmp_path):
    """Tilda нередко копирует артикул карточки во все editions — тогда свои sku
    бесполезны, и без отката все варианты стали бы одним SKU."""
    payload = {
        "parts": [],
        "products": [
            {
                "uid": 901,
                "title": "Панель",
                "sku": "P-901",
                "price": "100",
                "editions": [
                    {"uid": 11, "sku": "P-901", "options": [{"title": "Цвет", "value": "Белый"}]},
                    {"uid": 22, "sku": "P-901", "options": [{"title": "Цвет", "value": "Чёрный"}]},
                ],
            }
        ],
    }
    path = tmp_path / "feed.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    rows, _ = parse_tilda(path)
    assert {row.sku for row in rows} == {"P-901-11", "P-901-22"}
    assert len({row.sku for row in rows}) == len(rows)


# --- Коды причин (NEC-548) -------------------------------------------------


def _feed(tmp_path, products):
    payload = {"total": len(products), "parts": [], "options": [], "products": products}
    path = tmp_path / "feed.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _product(**overrides):
    base = {"uid": 1, "title": "Диван «Осло»", "price": "1000", "externalid": "SKU-1"}
    base.update(overrides)
    return base


def test_brand_rides_on_every_variant_of_the_card(tmp_path):
    """Бренд — поле карточки, и каждый вариант группы несёт его целиком."""
    product = _product(
        brand=" Parento ",
        editions=[
            {"uid": 11, "price": "1000"},
            {"uid": 12, "price": "1200"},
        ],
    )
    rows, errors = parse_tilda(_feed(tmp_path, [product]))
    assert errors == []
    assert [row.brand for row in rows] == ["Parento", "Parento"]


def test_missing_or_blank_brand_is_none(tmp_path):
    rows, _ = parse_tilda(
        _feed(
            tmp_path,
            [_product(), _product(uid=2, externalid="SKU-2", brand="   ")],
        )
    )
    assert [row.brand for row in rows] == [None, None]


def test_empty_price_is_coded_price_missing(tmp_path):
    """Ровно этот код открывает экран «покажите, где у вас цена»."""
    _, [issue] = parse_tilda(_feed(tmp_path, [_product(price="")]))
    assert issue.code == "price_missing"
    assert issue.subject == "Товар 1"
    # строка в stats.parse_errors не изменилась: её читают оба фронта
    assert str(issue) == "Товар 1: цена — цена пуста"


def test_unreadable_price_is_not_price_missing(tmp_path):
    """«Договорная» в цене не лечится показом другого поля: цена уже здесь."""
    _, [issue] = parse_tilda(_feed(tmp_path, [_product(price="договорная")]))
    assert issue.code == "price_invalid"


def test_empty_title_is_coded_name_missing(tmp_path):
    _, [issue] = parse_tilda(_feed(tmp_path, [_product(title="")]))
    assert issue.code == "name_missing"
    assert str(issue) == "Товар 1: пустой title"


def test_unreadable_side_field_is_coded_value_invalid(tmp_path):
    """Остаток и старая цена не мешают товару попасть на витрину."""
    rows, [issue] = parse_tilda(_feed(tmp_path, [_product(quantity="много")]))
    assert issue.code == "value_invalid"
    assert len(rows) == 1


def test_an_issue_carries_the_name_and_sku_the_shop_can_find(tmp_path):
    """«Товар 178375301304» компания у себя не найдёт: она видит название.

    Uid Tilda — внутренний идентификатор выгрузки. Название и артикул у парсера
    в руках ровно в тот момент, когда он отказывает, и терялись они только по
    дороге до экрана.
    """
    feed = tmp_path / "feed.json"
    feed.write_text(
        '{"products": [{"uid": "178375301304", "sku": "STUL-1",'
        ' "title": "Кресло Осло", "price": "", "descr": "", "partuids": "[]"}],'
        ' "parts": []}',
        encoding="utf-8",
    )
    _, errors = parse_tilda(feed)

    [issue] = errors
    assert issue.code == "price_missing"
    assert issue.name == "Кресло Осло"
    assert issue.sku == "STUL-1"


def test_a_product_without_any_identifier_is_coded_not_free_text(tmp_path):
    """Строка вместо ParseIssue уезжала в код `unknown`.

    Там она группировалась по тексту вместе с чужими бедами, и экран не мог
    вывести из неё никакого действия.
    """
    feed = tmp_path / "feed.json"
    feed.write_text(
        '{"products": [{"title": "Без ничего", "price": "100", "partuids": "[]"}],'
        ' "parts": []}',
        encoding="utf-8",
    )
    _, errors = parse_tilda(feed)

    [issue] = errors
    assert issue.code == "sku_missing"
    assert issue.name == "Без ничего"
