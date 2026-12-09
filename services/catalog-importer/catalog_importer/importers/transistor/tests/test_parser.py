from decimal import Decimal
from pathlib import Path
from shutil import copyfile

import pytest

from catalog_importer.importers.transistor.parser import parse_transistor
from catalog_importer.importers.xlsx.product_row import (
    FormatNotRecognized,
    ImportValidationError,
    IssueCode,
)

_FIXTURES = Path(__file__).parent / "fixtures"


def _products() -> Path:
    return _FIXTURES / "products.xml"


def _row(rows, sku):
    return next(r for r in rows if r.sku == sku)


def test_rejects_wrong_extension(tmp_path):
    path = tmp_path / "products.txt"
    path.write_text("<data/>", encoding="utf-8")
    with pytest.raises(ImportValidationError):
        parse_transistor(path)


def test_foreign_root_is_not_our_format(tmp_path):
    path = tmp_path / "products.xml"
    path.write_text(
        '<?xml version="1.0"?><yml_catalog><shop/></yml_catalog>', encoding="utf-8"
    )
    with pytest.raises(FormatNotRecognized):
        parse_transistor(path)


def test_requires_groups_dictionary_next_to_products(tmp_path):
    copyfile(_products(), tmp_path / "products.xml")
    with pytest.raises(ImportValidationError, match="groups.xml"):
        parse_transistor(tmp_path / "products.xml")


def test_obsolete_products_are_skipped():
    rows, _ = parse_transistor(_products())
    assert [r.sku for r in rows] == ["061926", "063258", "000002"]


def test_core_fields_of_a_piece_product():
    rows, _ = parse_transistor(_products())
    row = _row(rows, "061926")
    assert row.name.startswith("Блок питания ARV-DRP75-24-Y")
    assert row.price == Decimal("7499.80")
    assert row.unit == "шт"
    assert row.brand == "Arlight"
    assert row.old_price is None


def test_retail_price_is_taken_never_the_dealer_price():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "063258").price == Decimal("1388")


def test_quantity_read_from_free_stock_with_padded_unit_code():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "063258").quantity == Decimal("900")
    assert _row(rows, "063258").unit == "м"


def test_quantity_is_none_when_there_is_no_stock_line():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "061926").quantity is None


def test_category_path_is_two_levels_from_the_main_group():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "061926").category_source == (
        "Источники питания > Блоки питания на DIN-рейку"
    )


def test_main_group_wins_over_the_others():
    rows, _ = parse_transistor(_products())
    # у 061926 две группы: 211 (isMain) и 210 — путь строится по основной
    assert _row(rows, "063258").category_source == "Светодиодные ленты > Узкие ленты"


def test_unknown_group_is_reported_as_a_missing_reference():
    _, errors = parse_transistor(_products())
    issue = next(e for e in errors if e.sku == "000002")
    assert issue.code == IssueCode.REFERENCE_MISSING
    assert "999999" in issue.text


def test_product_of_an_unknown_group_still_reaches_the_catalog():
    rows, _ = parse_transistor(_products())
    # без категории строка уедет в pending_category, но терять товар нельзя
    assert _row(rows, "000002").category_source is None


def test_series_becomes_a_characteristic():
    rows, _ = parse_transistor(_products())
    values = {c.name: c.value for c in _row(rows, "063258").characteristics}
    assert values["Серия"] == "CSP X420"


def test_series_is_not_a_variation_axis():
    rows, _ = parse_transistor(_products())
    assert all(not c.is_axis for c in _row(rows, "063258").characteristics)


def test_product_on_demand_status_becomes_is_custom():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "000002").is_custom is True
    assert _row(rows, "061926").is_custom is False


def test_production_status_name_rides_as_extra_info():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "061926").extra_info == "Новинка"


def test_warranty_months_are_written_the_way_people_read_them():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "061926").warranty == "5 лет"
    assert _row(rows, "063258").warranty == "3 года"


def _values(rows, sku):
    return {c.name: c.value for c in _row(rows, sku).characteristics}


def test_description_carries_the_supplier_text():
    rows, _ = parse_transistor(_products())
    description = _row(rows, "061926").description
    assert description is not None
    assert description.startswith("Источник напряжения с гальванической развязкой")


def test_application_text_is_not_lost():
    rows, _ = parse_transistor(_products())
    assert "электрический щит" in _row(rows, "061926").description


def test_ip_rating_extracted_from_the_name():
    rows, _ = parse_transistor(_products())
    assert _values(rows, "061926")["Степень защиты"] == "IP20"


def test_colour_temperature_extracted_from_the_name():
    rows, _ = parse_transistor(_products())
    assert _values(rows, "063258")["Цветовая температура"] == "6000 K"


def test_beam_angle_and_cri_extracted_from_the_description():
    rows, _ = parse_transistor(_products())
    values = _values(rows, "063258")
    assert values["Угол свечения"] == "160°"
    assert values["Индекс цветопередачи"] == "90"


def test_power_per_metre_is_not_confused_with_power():
    rows, _ = parse_transistor(_products())
    values = _values(rows, "063258")
    assert values["Мощность на метр"] == "10 Вт/м"
    assert "Мощность" not in values


def test_minimal_cut_extracted_for_tape():
    rows, _ = parse_transistor(_products())
    assert _values(rows, "063258")["Минимальный отрезок"] == "16.67 мм"


def test_packing_norm_becomes_a_characteristic():
    rows, _ = parse_transistor(_products())
    # катушка 20 м: кратность не выдумываем, но покупатель должен её видеть
    assert _values(rows, "063258")["Норма упаковки"] == "20 м"


def test_package_dimensions_are_given_in_millimetres():
    rows, _ = parse_transistor(_products())
    assert _values(rows, "061926")["Габариты упаковки"] == "147 × 45 × 145 мм"


def test_package_weight_becomes_a_characteristic():
    rows, _ = parse_transistor(_products())
    assert _values(rows, "061926")["Вес упаковки"] == "0.5 кг"


def test_country_becomes_a_characteristic():
    rows, _ = parse_transistor(_products())
    assert _values(rows, "061926")["Страна изготовителя"] == "КИТАЙ"


def test_no_characteristic_is_empty():
    rows, _ = parse_transistor(_products())
    for row in rows:
        assert all(c.name and c.value for c in row.characteristics)


def _with_products(tmp_path: Path, products_xml: str) -> Path:
    for dictionary in ("groups.xml", "brands.xml", "units.xml", "series.xml", "statuses.xml"):
        copyfile(_FIXTURES / dictionary, tmp_path / dictionary)
    path = tmp_path / "products.xml"
    path.write_text(products_xml, encoding="utf-8")
    return path


def _product_with_files(files: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><data version="3.00"><product>'
        "<article>777</article><name>Товар</name>"
        '<groups><group isMain="1">111</group></groups>'
        "<obsolete>0</obsolete><unit>796</unit>"
        '<prices currency="RUB"><price type="retail">10</price></prices>'
        f"<files>{files}</files></product></data>"
    )


def _url(file_id: str) -> str:
    return f"https://assets.transistor.ru/files/v3/sites/file.file?id={file_id}"


def test_main_photo_comes_first_whatever_the_file_order():
    rows, _ = parse_transistor(_products())
    assert _row(rows, "061926").image_urls[0] == _url("M1")
    assert _row(rows, "063258").image_urls == (_url("M2"), _url("P2"))


def test_documents_are_not_product_photos():
    rows, _ = parse_transistor(_products())
    assert _url("D1") not in _row(rows, "061926").image_urls


def test_drawings_are_not_product_photos():
    rows, _ = parse_transistor(_products())
    # чертёж приезжает с mime image/jpeg, но карточке товара он не фотография
    assert _url("W1") not in _row(rows, "061926").image_urls


def test_photo_count_is_capped(tmp_path):
    files = "".join(
        f'<file type="photo" mime="image/jpeg" id="P{i}" name="p{i}.jpg">{_url(f"P{i}")}</file>'
        for i in range(20)
    )
    rows, _ = parse_transistor(_with_products(tmp_path, _product_with_files(files)))
    assert len(rows[0].image_urls) == 10


def test_files_without_a_url_are_skipped(tmp_path):
    files = (
        '<file type="photo-main" mime="image/jpeg" id="E1" name="e.jpg"></file>'
        f'<file type="photo" mime="image/jpeg" id="P0" name="p.jpg">{_url("P0")}</file>'
    )
    rows, _ = parse_transistor(_with_products(tmp_path, _product_with_files(files)))
    assert rows[0].image_urls == (_url("P0"),)


def test_our_root_without_products_is_a_broken_file_not_a_foreign_format(tmp_path):
    # корень `data` носят и справочники: ткнуть фидом в groups.xml — обычная
    # ошибка, и ответ на неё «тут нет товаров», а не «формат незнакомый»
    path = _with_products(tmp_path, '<?xml version="1.0"?><data version="3.00"/>')
    with pytest.raises(ImportValidationError, match="ни одного товара"):
        parse_transistor(path)


def test_round_dimensions_keep_their_trailing_zeros(tmp_path):
    # 0.28 м это 280 мм, а не 28: обрезка нулей касается только дробной части
    products = (
        '<?xml version="1.0" encoding="UTF-8"?><data version="3.00"><product>'
        "<article>778</article><name>Товар</name>"
        '<groups><group isMain="1">111</group></groups>'
        "<obsolete>0</obsolete><unit>796</unit>"
        '<prices currency="RUB"><price type="retail">10</price></prices>'
        '<package><length unit="6">0.28</length><width unit="6">0.236</width>'
        '<height unit="6">0.010</height></package>'
        "<files/></product></data>"
    )
    rows, _ = parse_transistor(_with_products(tmp_path, products))
    values = {c.name: c.value for c in rows[0].characteristics}
    assert values["Габариты упаковки"] == "280 × 236 × 10 мм"
