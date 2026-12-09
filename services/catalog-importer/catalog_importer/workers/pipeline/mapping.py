from __future__ import annotations

from decimal import Decimal

from catalog_importer.importers.xlsx import ProductRow


def _decimal_str(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _put_optional(payload: dict, key: str, value) -> None:
    if value is None:
        return
    payload[key] = value


def map_row_to_payload(
    row: ProductRow, category_id: int | None, source_category_norm: str | None = None
) -> dict:
    """Собрать payload товара для api-server.

    `category_id=None` — папка поставщика ещё не сопоставлена: api-server пишет
    товар без категории, не публичным, и категорию ему поставит сопоставление
    по `source_category_norm`.

    `category_explicit` — категория указана в файле номером (`[#id]`): это
    выбор человека, api-server ставит её поверх папки и путь папки не стирает.
    """
    payload: dict = {
        "sku": row.sku,
        "name": row.name,
        "price": _decimal_str(row.price),
        "category_id": category_id,
        "source_category_norm": source_category_norm,
        "group_key": row.group_key or row.sku,
        "is_custom": row.is_custom,
        "is_published": row.is_published,
        "quantity": _decimal_str(row.quantity),
        # Значения всех характеристик (включая осевые) пишутся в attributes →
        # product_attributes. Имена осей дополнительно идут в
        # variation_axis_attributes — поля дополняют друг друга, а не исключают.
        "attributes": {c.name: c.value for c in row.characteristics},
        "variation_axis_attributes": [c.name for c in row.characteristics if c.is_axis],
    }
    if row.category_id is not None:
        payload["category_explicit"] = True
    if row.image_urls:
        # api-server сверит их с фото товара и ответит `images_unchanged`.
        payload["image_urls"] = list(row.image_urls)
    _put_optional(payload, "old_price", _decimal_str(row.old_price))
    _put_optional(payload, "unit", row.unit)
    _put_optional(payload, "brand", row.brand)
    _put_optional(payload, "about_product", row.about_product)
    _put_optional(payload, "equipment", row.equipment)
    _put_optional(payload, "warranty", row.warranty)
    _put_optional(payload, "extra_info", row.extra_info)
    _put_optional(payload, "description", row.description)
    return payload
