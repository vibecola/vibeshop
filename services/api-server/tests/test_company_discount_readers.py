"""Каждый запрос, читающий цену товара, решён: со скидкой компании или без (NEC-612).

Скидка считается при чтении, поэтому забытый читатель показывает цену без неё.
Новый файл с `p.price` должен попасть в один из двух списков — тест падает,
пока решение не принято явно.
"""

import re
from pathlib import Path

APP = Path("app")
_PRICE = re.compile(r"\b(?:p|pr)\.price\b")

# Считают цену к оплате (корзина, заказ): обязаны выбирать колонку скидки.
# файл -> что обязана выбирать его колонка скидки.
WITH_DISCOUNT = {
    "app/repositories/cart_pricing.py": "product_blago_promo",
    "app/repositories/orders.py": "product_blago_promo",
}

_STOREFRONT = "витрина — полная цена, скидка только в корзине (БЛАГО)"

# Работают с ценой, которую задала компания, — намеренно.
RAW_PRICE = {
    "app/typesense/sync.py": _STOREFRONT,
    "app/typesense/reindex.py": _STOREFRONT,
    "app/repositories/products.py": _STOREFRONT,
    "app/repositories/feed_products.py": _STOREFRONT,
    "app/repositories/favorites.py": _STOREFRONT,
    "app/repositories/projects.py": _STOREFRONT,
    "app/repositories/articles.py": _STOREFRONT,
    "app/repositories/catalog_export.py": "выгрузка xlsx: повторная загрузка записала бы сниженную цену как исходную",
    "app/repositories/catalog_overview.py": "админский обзор каталога",
    "app/repositories/company_analytics.py": "аналитика кабинета компании",
    "app/repositories/specialist_analytics.py": "аналитика кабинета специалиста",
    "app/repositories/company_discount_sql.py": "сама колонка скидки",
    "app/repositories/company_discounts.py": "сам считает охват скидки через функцию",
    # комплектация: предложение компании называет её собственную цену и скидку,
    # БЛАГО действует только в корзине и при оформлении
    "app/repositories/procurement.py": "комплектация: собственная цена компании в её предложении",
}


def _files_reading_price() -> set[str]:
    return {
        path.as_posix()
        for path in APP.rglob("*.py")
        if _PRICE.search(path.read_text(encoding="utf-8"))
    }


def test_every_price_reader_is_decided():
    undecided = _files_reading_price() - set(WITH_DISCOUNT) - set(RAW_PRICE)
    assert not undecided, f"решите, нужна ли скидка компании: {sorted(undecided)}"


def test_readers_select_the_discount_column():
    for name in sorted(WITH_DISCOUNT):
        text = Path(name).read_text(encoding="utf-8")
        assert WITH_DISCOUNT[name] in text, name


def test_lists_do_not_rot():
    reading = _files_reading_price()
    stale = (set(WITH_DISCOUNT) | set(RAW_PRICE)) - reading
    assert not stale, f"файл больше не читает цену, уберите из списка: {sorted(stale)}"


def test_no_storefront_reader_selects_discount_column():
    for name, reason in RAW_PRICE.items():
        if reason != _STOREFRONT:
            continue
        text = Path(name).read_text(encoding="utf-8")
        for marker in ("COMPANY_DISCOUNT_SQL", "product_company_discount", "product_blago_promo"):
            assert marker not in text, f"{name}: {marker}"
