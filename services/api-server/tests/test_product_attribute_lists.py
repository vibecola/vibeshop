"""Несколько значений одной характеристики в карточке товара (NEC-591, ревью).

Разбор наборов при записи («Хром;белый» → Хром, Белый) и решения по значениям
дают товару несколько значений одной характеристики. Карточка обязана уметь их
отправить обратно: иначе при любом сохранении — поменяли цену — выживало бы
последнее, а остальные удалялись.
"""

from app.models.products import ProductCreate, ProductUpdate


def test_update_accepts_several_values_of_one_attribute():
    item = ProductUpdate(attributes={"цвет": ["хром", "белый"], "стиль": "лофт"})
    assert item.attributes == {"Цвет": ["Хром", "Белый"], "Стиль": "Лофт"}


def test_create_accepts_several_values_of_one_attribute():
    item = ProductCreate(product_group_id=1, name="Люстра", attributes={"цвет": ["хром", "белый"]})
    assert item.attributes == {"Цвет": ["Хром", "Белый"]}
