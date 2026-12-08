"""Скидка компании в строке товара (NEC-612).

SQL отдаёт её одной колонкой `company_discount` (jsonb или NULL, см.
`repositories/company_discount_sql.py`). Здесь она раскладывается в поля,
которые уходят в ответ API, документ Typesense и снимок заказа.
"""

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal

DISCOUNT_FIELDS = (
    "price_before_company_discount",
    "company_discount_percent",
    "company_discount_ends_at",
    "company_discount_id",
)


def apply_company_discount(row: Mapping, *, keep_price: bool = False) -> dict:
    """Строка товара с ценой к оплате и полями скидки (None, если скидки нет).

    keep_price — для кабинета: `price` остаётся ценой, которую задала компания,
    а процент и срок скидки идут справочно. Форма правки товара сохраняет то,
    что получила в `price`; сниженная цена там стала бы исходной.
    """
    out = dict(row)
    if "company_discount" not in out and "company_discount_percent" in out:
        # Строка уже разложена: второй вызов обнулил бы поля, оставив цену.
        return out
    raw = out.pop("company_discount", None)
    if isinstance(raw, str):
        # Соединение без кодека jsonb отдаёт значение строкой.
        raw = json.loads(raw)
    if not raw:
        for field in DISCOUNT_FIELDS:
            out[field] = None
        return out
    if keep_price:
        out["price_before_company_discount"] = None
    else:
        out["price_before_company_discount"] = out.get("price")
        out["price"] = Decimal(raw["price"])
    out["company_discount_percent"] = int(raw["percent"])
    # У бессрочной скидки срока нет: процент есть, а момент окончания — None.
    ends_at = raw.get("ends_at")
    out["company_discount_ends_at"] = None if ends_at is None else datetime.fromtimestamp(int(ends_at), UTC)
    out["company_discount_id"] = int(raw["id"])
    return out
