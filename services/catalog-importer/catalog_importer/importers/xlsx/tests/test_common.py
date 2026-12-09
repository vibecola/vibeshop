from decimal import Decimal

import pytest

from catalog_importer.importers.xlsx.v1.common import (
    SYSTEM_HEADERS,
    MissingValueError,
    normalize_header,
    parse_decimal,
    parse_optional_decimal,
    parse_optional_str,
    parse_required_str,
    parse_yesno,
)


# normalize_header
@pytest.mark.parametrize("raw,expected", [
    ("Артикул", "Артикул"),
    ("  Артикул  ", "Артикул"),
    ("\tАртикул\n", "Артикул"),
    ("", ""),
    (None, ""),
    (123, "123"),
])
def test_normalize_header(raw, expected):
    assert normalize_header(raw) == expected


# parse_yesno
@pytest.mark.parametrize("raw,expected", [
    ("да", True), ("Да", True), ("ДА", True),
    ("yes", True), ("YES", True),
    ("true", True), ("1", True), (1, True), ("+", True),
    ("нет", False), ("Нет", False),
    ("no", False), ("false", False), ("0", False), (0, False), ("-", False),
])
def test_parse_yesno_known(raw, expected):
    assert parse_yesno(raw) == expected


def test_parse_yesno_empty_returns_none():
    assert parse_yesno(None) is None
    assert parse_yesno("") is None
    assert parse_yesno("   ") is None


def test_parse_yesno_invalid_raises():
    with pytest.raises(ValueError, match="да/нет"):
        parse_yesno("может быть")


# parse_decimal
@pytest.mark.parametrize("raw,expected", [
    ("100", Decimal("100")),
    (100, Decimal("100")),
    (100.5, Decimal("100.5")),
    ("100.5", Decimal("100.5")),
    ("100,5", Decimal("100.5")),
    ("1 000,50", Decimal("1000.50")),
    ("1\xa0000", Decimal("1000")),  # неразрывный пробел
])
def test_parse_decimal_valid(raw, expected):
    assert parse_decimal(raw) == expected


def test_parse_decimal_empty_raises():
    with pytest.raises(ValueError, match="пуст"):
        parse_decimal(None)


def test_parse_decimal_negative_raises():
    with pytest.raises(ValueError, match="отрицательн"):
        parse_decimal("-100")


def test_parse_decimal_garbage_raises():
    with pytest.raises(ValueError, match="не число"):
        parse_decimal("abc")


def test_parse_optional_decimal_empty_returns_none():
    assert parse_optional_decimal(None, field_name="Остаток") is None
    assert parse_optional_decimal("", field_name="Остаток") is None


def test_parse_optional_decimal_negative_raises_with_field_name():
    with pytest.raises(ValueError, match="Остаток"):
        parse_optional_decimal("-1", field_name="Остаток")


# parse_required_str
def test_parse_required_str_strips():
    assert parse_required_str("  hello  ") == "hello"


def test_parse_required_str_empty_raises():
    with pytest.raises(ValueError, match="пуст"):
        parse_required_str(None)
    with pytest.raises(ValueError, match="пуст"):
        parse_required_str("   ")


def test_parse_required_str_int():
    assert parse_required_str(42) == "42"


# parse_optional_str
@pytest.mark.parametrize("raw,expected", [
    ("hello", "hello"),
    ("  hello  ", "hello"),
    (None, None),
    ("", None),
    ("   ", None),
    (42, "42"),
])
def test_parse_optional_str(raw, expected):
    assert parse_optional_str(raw) == expected


# SYSTEM_HEADERS
def test_system_headers_include_required():
    assert "Артикул" in SYSTEM_HEADERS
    assert "Название" in SYSTEM_HEADERS
    assert "Цена" in SYSTEM_HEADERS
    assert "Остаток" in SYSTEM_HEADERS
    assert "Фото 1" in SYSTEM_HEADERS
    assert "Фото 8" in SYSTEM_HEADERS
    assert "В наличии" not in SYSTEM_HEADERS


def test_system_headers_keys_are_canonical_strings():
    for header in SYSTEM_HEADERS:
        assert isinstance(header, str)
        assert header == header.strip()


# --- Пусто и неправильно — разные беды (NEC-548) ---------------------------
#
# Кодам причин нужно отличать «цену не заполнили» от «в цене написано не
# число»: первое чинит продавец у себя или правило источника, второе всегда
# правка в выгрузке. Различие живёт в типе исключения, а не в его тексте:
# по тексту его уже пробовали ловить, и любая правка формулировки ломала
# разбор задним числом.


def test_empty_price_raises_the_missing_kind():
    with pytest.raises(MissingValueError):
        parse_decimal("")
    with pytest.raises(MissingValueError):
        parse_decimal(None)


def test_unreadable_price_is_not_the_missing_kind():
    with pytest.raises(ValueError) as bad:
        parse_decimal("абв")
    assert not isinstance(bad.value, MissingValueError)

    with pytest.raises(ValueError) as negative:
        parse_decimal("-10")
    assert not isinstance(negative.value, MissingValueError)


def test_missing_value_error_is_still_a_value_error():
    """Вызывающие ловят ValueError и не должны об этом узнать."""
    assert issubclass(MissingValueError, ValueError)
