"""Сборка `ProductResponse` из строк БД — одна на два пути чтения.

Детальная ручка читает один товар (четыре запроса по id), лента — страницу
(четыре запроса по списку id). Модель у них одна и та же: у приложения один
товар, и две сборки одной модели со временем разошлись бы — поэтому
отображение строк в словарь живёт здесь, а не в каждом из путей.

company_full=False — короткий блок компании, без контактов, телефонов и
филиалов. Эти три поля единственные, кто растёт от размера компании, а не от
товара, и на странице из двадцати карточек одной компании повторились бы
двадцать раз дословно. «Как связаться» нужно на экране товара, и там
company_full=True.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from app.utils.company_discount import apply_company_discount
from app.utils.short_code import build_share_url, encode_id

# attribute_unit обязателен: без него ProductAttributeOut не соберёт подпись
# с единицей («Ширина, мм»), и display_name молча совпадёт с именем.
_ATTRIBUTE_FIELDS = (
    "id", "attribute_id", "attribute_name", "attribute_unit", "display_value", "color_hex",
    "render_type", "base_color", "base_color_hex", "sort_order", "is_variation_axis",
)
_VARIANT_FIELDS = ("id", "name", "thumbnail_url", "image_url", "variation_attrs")


def _json_list(value) -> list:
    """jsonb из asyncpg приходит списком, но часть путей отдаёт его строкой."""
    if not value:
        return []
    if isinstance(value, str):
        return json.loads(value)
    return list(value)


def build_product_card(
    product: Mapping,
    *,
    images: Sequence[Mapping],
    attributes: Sequence[Mapping],
    variants: Sequence[Mapping],
    company_full: bool,
) -> dict:
    # Витрина — полная цена: колонки скидки в строке нет, поля company_discount_* остаются
    # None (скидка компании теперь только в корзине, БЛАГО).
    card = apply_company_discount(product)
    card["product_group_id"] = card.pop("group_id", None)
    company = {
        "id": card["company_id"],
        "name": card.pop("company_name", None),
        "about": card.pop("company_about", None),
        "logo": card.pop("company_logo", None),
        "logo_thumbnail": card.pop("company_logo_thumbnail", None),
        "address": card.pop("company_address", None) if company_full else None,
        "contacts": _json_list(card.pop("company_contacts", None)) if company_full else [],
        "phones": _json_list(card.pop("company_phones", None)) if company_full else [],
        "branches": _json_list(card.pop("company_branches", None)) if company_full else [],
    }
    # Короткая форма всё равно должна вынести эти ключи из карточки: иначе они
    # уедут в ответ рядом с блоком компании как лишние поля.
    for key in ("company_address", "company_contacts", "company_phones", "company_branches"):
        card.pop(key, None)
    product_id = int(card["id"])
    return {
        **card,
        "company": company,
        "share_code": encode_id(product_id),
        "share_url": build_share_url("product", product_id),
        "images": [dict(image) for image in images],
        "attributes": [{field: a[field] for field in _ATTRIBUTE_FIELDS} for a in attributes],
        "variants": [{field: v[field] for field in _VARIANT_FIELDS} for v in variants],
    }
