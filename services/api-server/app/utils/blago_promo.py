"""Промокод БЛАГО: расчёт строк корзины (NEC-612).

Единое ядро для расчёта корзины и оформления заказа: обе ручки берут цену
отсюда, поэтому сумма в корзине и в заказе не может разойтись.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

PROMO_CODE = "БЛАГО"
# Значение заголовка X-Error-Code у 400 «Промокод не найден» при оформлении.
PROMO_NOT_FOUND = "promo_not_found"
_KOPECK = Decimal("0.01")


def normalize_promo_code(raw: str | None) -> str | None:
    """Пустой ввод — «кода нет»; регистр и пробелы по краям не различаются."""
    if raw is None:
        return None
    code = raw.strip().upper()
    return code or None


def to_kopecks(amount: Decimal) -> Decimal:
    """Сумма до копеек: дробное количество (1.335 м²) даёт доли копейки.

    Половина — от нуля, как округляет Postgres, записывая total_amount в
    numeric(14, 2) и считая round() в PROMO_DISCOUNT_SQL.
    """
    return amount.quantize(_KOPECK, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PricedLine:
    product_id: int
    company_id: int
    quantity: Decimal
    available_quantity: Decimal | None
    # NULL — допустимое состояние опубликованного товара («цена по запросу»).
    price: Decimal | None
    price_before_promo: Decimal | None
    # Разобранный jsonb строки даже без кода: по нему считается available_promos.
    promo: dict | None


def _parse_promo(raw) -> dict | None:
    if isinstance(raw, str):
        # Соединение без кодека jsonb отдаёт значение строкой.
        raw = json.loads(raw)
    return raw or None


def price_lines(
    rows: Sequence[Mapping],
    quantities: Mapping[int, Decimal],
    promo_code: str | None,
) -> list[PricedLine]:
    """Цена к оплате по каждой строке; скидка — только при коде БЛАГО и действующей акции."""
    apply = normalize_promo_code(promo_code) == PROMO_CODE
    lines: list[PricedLine] = []
    for row in rows:
        promo = _parse_promo(row.get("promo"))
        raw_price = row["price"]
        price = None if raw_price is None else Decimal(raw_price)
        before: Decimal | None = None
        if apply and promo and price is not None:
            before = price
            price = Decimal(promo["price"])
        lines.append(
            PricedLine(
                product_id=row["id"],
                company_id=row["company_id"],
                quantity=quantities[row["id"]],
                available_quantity=row.get("quantity"),
                price=price,
                price_before_promo=before,
                promo=promo,
            )
        )
    return lines
