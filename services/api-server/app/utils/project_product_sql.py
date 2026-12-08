"""Какой товар интерьера можно показать покупателю — одно правило для API и индекса.

Ровно то правило, по которому карточка товара (`services/products.get_product`,
public_only) отвечает 404. Шире — и приложение рисует плитку, нажатие на которую
приводит в «Не найдено» (компания потеряла верификацию, товар снят с публикации,
у группы нет категории, аккаунт компании удалён), а счётчик «N товаров» обещает
то, чего в интерьере не видно.

Строка связи `project_products` при этом остаётся: компания вернёт верификацию —
товар вернётся в интерьер сам. Редакторы интерьера показывают все живые товары,
иначе сохранение из редактора стёрло бы скрытые связи навсегда.

Отдельным модулем, а не в репозитории: его читают и репозитории (карточка
проекта, лента, статьи), и `typesense/sync.py` (product_count в документе
проекта), а синхронизация индекса от репозиториев не зависит.
"""


def public_project_product_sql(alias: str) -> str:
    """Условие публичности товара интерьера; `alias` — алиас mydb.products в запросе."""
    return f"""
    {alias}.deleted_at IS NULL
    AND {alias}.is_published
    AND EXISTS (
        SELECT 1
        FROM mydb.productgroup ppg
        JOIN mydb.companies pc ON pc.id = ppg.company_id
        WHERE ppg.id = {alias}.group_id
          AND ppg.deleted_at IS NULL
          AND ppg.category_id IS NOT NULL
          AND pc.is_verified
          AND NOT EXISTS (
              SELECT 1 FROM mydb.users pu
              WHERE pu.id = pc.user_id AND pu.deleted_at IS NOT NULL
          )
    )
"""
