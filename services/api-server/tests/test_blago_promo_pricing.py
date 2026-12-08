from decimal import Decimal

from app.repositories.cart_pricing import ORDERABLE_PRODUCT_SQL
from app.utils.blago_promo import normalize_promo_code, price_lines

PROMO = {"id": 3, "percent": 10, "price": "4500.00", "ends_at": None, "code": "БЛАГО"}


def _row(promo=PROMO):
    return {"id": 7, "company_id": 2, "price": Decimal("5000"), "quantity": Decimal("3"), "promo": promo}


def _price(code, promo=PROMO):
    return price_lines([_row(promo)], {7: Decimal("2")}, code)[0]


def test_normalize():
    assert normalize_promo_code(" благо ") == "БЛАГО"
    assert normalize_promo_code("") is None
    assert normalize_promo_code(None) is None


def test_price_lines_applies_with_code():
    line = _price("БЛАГО")
    assert line.price == Decimal("4500.00")
    assert line.price_before_promo == Decimal("5000")
    assert line.quantity == Decimal("2")


def test_price_lines_full_price_without_code():
    line = _price(None)
    assert line.price == 5000
    assert line.price_before_promo is None
    assert line.promo is not None


def test_price_lines_unknown_code_full_price():
    line = _price("СКИДКА")
    assert line.price == 5000
    assert line.price_before_promo is None


def test_price_lines_parses_jsonb_string_and_null():
    import json

    assert _price("БЛАГО", json.dumps(PROMO)).price == Decimal("4500.00")
    line = _price("БЛАГО", None)
    assert line.price == 5000 and line.promo is None


def test_orderable_sql_matches_checkout_filters():
    for fragment in (
        "pg.category_id IS NOT NULL",
        "c.is_published = TRUE",
        "c.is_verified = TRUE",
        "u.deleted_at IS NOT NULL",
        "product_blago_promo(p.id, p.group_id, p.price, p.old_price)",
    ):
        assert fragment in ORDERABLE_PRODUCT_SQL


def test_price_lines_null_price_passes_through_without_discount():
    row = {**_row(), "price": None}
    line = price_lines([row], {7: Decimal("2")}, "БЛАГО")[0]
    assert line.price is None
    assert line.price_before_promo is None
