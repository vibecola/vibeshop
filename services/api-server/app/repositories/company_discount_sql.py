"""Колонка скидки компании для запросов товаров (NEC-612).

Запрос, который отдаёт цену товара наружу, дописывает эту колонку в SELECT, а
сборщик ответа раскладывает её через `utils.company_discount.apply_company_discount`.
Сама `p.price` остаётся исходной: пути правки товара читают те же строки и
должны видеть цену, которую задала компания.

Таблица товаров в запросе должна называться `p`.
"""

COMPANY_DISCOUNT_SQL = (
    "mydb.product_company_discount(p.group_id, p.price, p.old_price) AS company_discount"
)
