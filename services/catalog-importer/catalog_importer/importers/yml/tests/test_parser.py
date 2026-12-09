from decimal import Decimal
from pathlib import Path

import pytest

from catalog_importer.importers.xlsx.product_row import ImportValidationError
from catalog_importer.importers.yml.parser import parse_yml

_FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> Path:
    return _FIXTURES / name


def test_rejects_wrong_extension(tmp_path):
    p = tmp_path / "x.txt"
    p.write_text("not xml", encoding="utf-8")
    with pytest.raises(ImportValidationError):
        parse_yml(p)


def test_rejects_non_xml(tmp_path):
    p = tmp_path / "x.yml"
    p.write_text("not xml", encoding="utf-8")
    with pytest.raises(ImportValidationError):
        parse_yml(p)


def test_rejects_missing_offers(tmp_path):
    p = tmp_path / "x.yml"
    p.write_text(
        '<?xml version="1.0"?><yml_catalog><shop></shop></yml_catalog>',
        encoding="utf-8",
    )
    with pytest.raises(ImportValidationError):
        parse_yml(p)


def test_accepts_sample_fixture():
    rows, errors = parse_yml(_fixture("sample.yml"))
    assert isinstance(rows, list)
    assert isinstance(errors, list)


def test_category_source_resolved_from_tree():
    rows, _ = parse_yml(_fixture("sample.yml"))
    r = next(r for r in rows if r.sku == "00-0220-6040")
    # полный путь корень→лист через parentId, а не только имя листа
    assert r.category_source == "Отопление > Полотенцесушители"


def test_offer_core_fields():
    rows, _ = parse_yml(_fixture("sample.yml"))
    r = next(r for r in rows if r.sku == "00-0220-6040")
    assert r.sku == "00-0220-6040"  # vendorCode
    assert r.name.startswith("ДР")
    assert r.price > 0
    assert r.old_price == Decimal("18000")
    assert r.quantity == Decimal("5")
    assert r.brand == "Сунержа"  # vendor
    assert len(r.image_urls) == 2  # >=1 picture
    assert any(c.name == "Цвет" for c in r.characteristics)
    assert any(c.name == "Страна происхождения" for c in r.characteristics)
    assert any(c.name == "Габариты" for c in r.characteristics)
    # пустой param пропускается
    assert all(c.name != "Подключение" for c in r.characteristics)
    assert r.description and "<br" not in r.description  # html очищен
    assert r.is_published is True


def test_sku_falls_back_to_id_when_no_vendorcode():
    rows, _ = parse_yml(_fixture("sample.yml"))
    # offer id=200 без vendorCode → sku == id
    r = next(r for r in rows if r.sku == "200")
    assert r.name == 'Кран шаровой 1/2"'


def test_offer_without_required_field_goes_to_errors():
    rows, errors = parse_yml(_fixture("sample.yml"))
    # offer id=300 без name → строка в errors, не в rows
    assert all(r.sku != "300" for r in rows)
    assert any("300" in str(e) for e in errors)
    # валидных offer ровно 2 (100, 200)
    assert len(rows) == 2


def _write_yml(tmp_path, categories_xml: str, offers_xml: str) -> Path:
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<yml_catalog><shop>"
        f"<categories>{categories_xml}</categories>"
        f"<offers>{offers_xml}</offers>"
        "</shop></yml_catalog>"
    )
    p = tmp_path / "feed.yml"
    p.write_text(content, encoding="utf-8")
    return p


def _offer(offer_id: str, category_id: str | None) -> str:
    cat = f"<categoryId>{category_id}</categoryId>" if category_id is not None else ""
    return f'<offer id="{offer_id}"><name>Товар {offer_id}</name><price>100</price>{cat}</offer>'


def test_multi_level_path_root_to_leaf(tmp_path):
    categories = (
        '<category id="1">Освещение</category>'
        '<category id="2" parentId="1">Люстры</category>'
        '<category id="3" parentId="2">Хрустальные</category>'
    )
    p = _write_yml(tmp_path, categories, _offer("a", "3"))
    rows, errors = parse_yml(p)
    assert errors == []
    assert rows[0].category_source == "Освещение > Люстры > Хрустальные"


def test_cycle_in_tree_yields_partial_path_and_warning(tmp_path):
    # 1 -> 2 -> 1 (цикл)
    categories = (
        '<category id="1" parentId="2">A</category><category id="2" parentId="1">B</category>'
    )
    p = _write_yml(tmp_path, categories, _offer("a", "1"))
    rows, errors = parse_yml(p)
    # не зависает, offer возвращается с усечённым (частичным) путём
    assert len(rows) == 1
    assert rows[0].category_source  # непустой частичный путь
    assert any("цикл" in str(e).lower() and "1" in str(e) for e in errors)


def test_broken_parent_yields_truncated_path_and_warning(tmp_path):
    # родитель 99 отсутствует в дереве
    categories = '<category id="2" parentId="99">Листовая</category>'
    p = _write_yml(tmp_path, categories, _offer("a", "2"))
    rows, errors = parse_yml(p)
    assert rows[0].category_source == "Листовая"  # усечено до валидной части
    assert any("99" in str(e) for e in errors)


def test_offer_with_unknown_category_keeps_row_with_none(tmp_path):
    categories = '<category id="1">Есть</category>'
    p = _write_yml(tmp_path, categories, _offer("a", "777"))
    rows, errors = parse_yml(p)
    assert len(rows) == 1
    assert rows[0].category_source is None
    assert errors == []


def test_offer_without_category_keeps_row_with_none(tmp_path):
    categories = '<category id="1">Есть</category>'
    p = _write_yml(tmp_path, categories, _offer("a", None))
    rows, errors = parse_yml(p)
    assert len(rows) == 1
    assert rows[0].category_source is None
    assert errors == []


def test_slash_in_category_name_preserved(tmp_path):
    # "/" внутри имени категории — не разделитель, сохраняется в пути дословно.
    categories = (
        '<category id="1">Краски/Лаки</category>'
        '<category id="2" parentId="1">Эмали</category>'
    )
    p = _write_yml(tmp_path, categories, _offer("a", "2"))
    rows, errors = parse_yml(p)
    assert errors == []
    assert rows[0].category_source == "Краски/Лаки > Эмали"


def test_deep_chain_truncated_at_depth_cap(tmp_path):
    # Цепочка глубже предела: путь усечён + ровно одно предупреждение о глубине.
    depth = 70
    parts = ["<category id=\"1\">c1</category>"]
    for i in range(2, depth + 1):
        parts.append(f'<category id="{i}" parentId="{i - 1}">c{i}</category>')
    p = _write_yml(tmp_path, "".join(parts), _offer("a", str(depth)))
    rows, errors = parse_yml(p)
    assert len(rows) == 1
    # путь усечён ровно до предела глубины: 64 сегмента → 63 разделителя
    assert rows[0].category_source.count(" > ") == 63
    assert any("глубина" in str(e).lower() for e in errors)


def test_diamond_shared_parent_resolves_both(tmp_path):
    # Два листа под общим валидным родителем — оба резолвятся корректно, без ошибок.
    categories = (
        '<category id="1">Корень</category>'
        '<category id="2" parentId="1">A</category>'
        '<category id="3" parentId="1">B</category>'
    )
    offers = _offer("a", "2") + _offer("b", "3")
    p = _write_yml(tmp_path, categories, offers)
    rows, errors = parse_yml(p)
    assert errors == []
    by_sku = {r.sku: r.category_source for r in rows}
    assert by_sku["a"] == "Корень > A"
    assert by_sku["b"] == "Корень > B"


def test_shared_broken_ancestor_warns_once(tmp_path):
    # Общий битый предок (99 отсутствует) у целого поддерева → одно предупреждение.
    categories = (
        '<category id="10" parentId="99">Битый</category>'
        '<category id="11" parentId="10">ЛистA</category>'
        '<category id="12" parentId="10">ЛистB</category>'
    )
    offers = _offer("a", "11") + _offer("b", "12")
    p = _write_yml(tmp_path, categories, offers)
    rows, errors = parse_yml(p)
    assert len(rows) == 2
    # усечено до валидной части
    assert {r.category_source for r in rows} == {"Битый > ЛистA", "Битый > ЛистB"}
    # дедуп: единственное предупреждение про отсутствующий узел 99
    assert sum(1 for e in errors if "99" in str(e)) == 1


# --- Коды причин (NEC-548) -------------------------------------------------


def _one_offer(tmp_path, offer_xml: str):
    _, errors = parse_yml(_write_yml(tmp_path, "", offer_xml))
    assert len(errors) == 1, errors
    return errors[0]


def test_offer_without_sku_is_coded_sku_missing(tmp_path):
    issue = _one_offer(tmp_path, "<offer><name>Кирпич</name><price>10</price></offer>")
    assert issue.code == "sku_missing"
    assert str(issue) == "Offer #1: нет vendorCode и id"


def test_offer_without_name_is_coded_name_missing(tmp_path):
    issue = _one_offer(tmp_path, '<offer id="7"><price>10</price></offer>')
    assert issue.code == "name_missing"


def test_offer_without_price_is_coded_price_missing(tmp_path):
    issue = _one_offer(tmp_path, '<offer id="7"><name>Кирпич</name></offer>')
    assert issue.code == "price_missing"


def test_offer_with_unreadable_price_is_coded_price_invalid(tmp_path):
    issue = _one_offer(
        tmp_path, '<offer id="7"><name>Кирпич</name><price>договорная</price></offer>'
    )
    assert issue.code == "price_invalid"


def test_offer_with_unreadable_count_is_coded_value_invalid(tmp_path):
    issue = _one_offer(
        tmp_path,
        '<offer id="7"><name>Кирпич</name><price>10</price><count>много</count></offer>',
    )
    assert issue.code == "value_invalid"


def test_broken_category_tree_is_coded_category_path_truncated(tmp_path):
    _, errors = parse_yml(
        _write_yml(
            tmp_path,
            '<category id="2" parentId="404">Кирпич</category>',
            '<offer id="7"><name>Кирпич</name><price>10</price><categoryId>2</categoryId></offer>',
        )
    )
    assert [e.code for e in errors] == ["category_path_truncated"]
