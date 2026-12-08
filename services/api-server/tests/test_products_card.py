"""Общий сборщик ProductResponse: одна модель на детальную ручку и на ленту."""
import json

from app.models.feed_products import FeedProductItem
from app.models.products import ProductResponse
from app.services.products_card import build_product_card

PRODUCT = {
    "id": 7, "group_id": 3, "category_id": 11, "company_id": 2, "name": "Диван",
    "sku": "SKU-1", "price": 1000, "old_price": 1200, "discount_percent": 17,
    "description": "Большой диван", "is_published": True, "is_custom": False,
    "unit": "шт", "quantity": 5, "brand": "IKEA", "about_product": None,
    "equipment": None, "warranty": None, "extra_info": None,
    "created_at": "2026-09-01T00:00:00+00:00",
    "company_is_verified": True,
    "company_name": "Мебельщик", "company_about": "О нас", "company_logo": "logo.png",
    "company_logo_thumbnail": "logo_thumb.webp", "company_address": "Сочи",
    "company_contacts": json.dumps([{"id": 1, "name": "tg", "value": "@m"}]),
    "company_phones": [], "company_branches": [],
}
IMAGES = [{"id": 1, "product_id": 7, "image_url": "a.jpg", "thumbnail_url": "a.webp",
           "alt_text": None, "sort_order": 0}]
ATTRS = [{"id": 4, "attribute_id": 9, "attribute_name": "Цвет", "attribute_unit": None, "display_value": "Белый",
          "color_hex": "#fff", "render_type": "color", "base_color": "Белый",
          "base_color_hex": "#fff", "sort_order": 0, "is_variation_axis": True}]
VARIANTS = [{"id": 8, "name": "Диван серый", "thumbnail_url": "b.webp",
             "image_url": "b.jpg", "variation_attrs": []}]


def test_card_validates_as_product_response():
    card = build_product_card(PRODUCT, images=IMAGES, attributes=ATTRS,
                              variants=VARIANTS, company_full=True)
    model = ProductResponse(**card)
    assert model.product_group_id == 3 and model.share_code and model.share_url
    assert model.images[0].image_url.endswith("a.jpg")
    assert model.attributes[0].attribute_name == "Цвет"
    assert model.variants[0].id == 8
    assert model.company is not None and model.company.contacts[0].value == "@m"


def test_feed_card_drops_only_the_company_contact_blocks():
    card = build_product_card(PRODUCT, images=IMAGES, attributes=ATTRS,
                              variants=VARIANTS, company_full=False)
    item = FeedProductItem(**card, position=3)
    assert item.company is not None
    # Короткий блок: кто продаёт — видно, «как связаться» приезжает на экране товара.
    assert item.company.name == "Мебельщик" and item.company.logo_thumbnail
    assert item.company.contacts == [] and item.company.phones == [] and item.company.branches == []
    # Всё остальное на месте и совпадает с детальной ручкой.
    full = build_product_card(PRODUCT, images=IMAGES, attributes=ATTRS,
                              variants=VARIANTS, company_full=True)
    ignored = {"company"}
    assert {k: v for k, v in card.items() if k not in ignored} == \
           {k: v for k, v in full.items() if k not in ignored}
    assert item.position == 3


def test_contacts_arrive_either_as_json_text_or_as_lists():
    # asyncpg отдаёт jsonb списком, но старые пути чтения передают строку.
    as_text = build_product_card({**PRODUCT, "company_phones": json.dumps([{"id": 2, "value": "+7"}])},
                                 images=[], attributes=[], variants=[], company_full=True)
    assert as_text["company"]["phones"][0]["value"] == "+7"
    as_list = build_product_card({**PRODUCT, "company_phones": [{"id": 2, "value": "+7"}]},
                                 images=[], attributes=[], variants=[], company_full=True)
    assert as_list["company"]["phones"][0]["value"] == "+7"


def test_card_label_is_the_suppliers_name():
    # Единица нашей характеристики доходит справочно, но в подпись не идёт:
    # карточка показывает имя, как его прислал поставщик.
    width = {**ATTRS[0], "id": 5, "attribute_id": 959, "attribute_name": "Ширина",
             "attribute_unit": "мм", "display_value": "2400", "color_hex": None,
             "render_type": "button", "base_color": None, "base_color_hex": None,
             "is_variation_axis": False}
    for full in (True, False):
        card = build_product_card(PRODUCT, images=[], attributes=[width], variants=[], company_full=full)
        attr = ProductResponse(**card).attributes[0]
        assert attr.attribute_unit == "мм" and attr.display_name == "Ширина"
