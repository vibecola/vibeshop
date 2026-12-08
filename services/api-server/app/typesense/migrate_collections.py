"""
Миграция схем существующих коллекций Typesense.

Добавляет новые поля в уже существующие коллекции без их пересоздания.
Typesense поддерживает добавление полей через PATCH /collections/{name}.

Запуск:
    uv run python -m app.typesense.migrate_collections
"""
from typesense.exceptions import ObjectNotFound

from app.typesense.client import get_typesense_client
from app.utils.logging import get_logger

logger = get_logger("typesense.migrate")

# Миграции: {имя_коллекции: список полей для добавления}
# Поля добавляются атомарно — если поле уже существует, Typesense вернёт ошибку.
# Поэтому каждую миграцию нужно запускать только один раз.
MIGRATIONS: list[dict] = [
    {
        "collection": "specialists",
        "description": "2026-03-03: добавить города и флаг is_nationwide",
        "fields": [
            {"name": "is_nationwide", "type": "bool",    "facet": True},
            {"name": "city_ids",      "type": "int32[]", "facet": True, "optional": True},
        ],
    },
    {
        "collection": "products",
        "description": "2026-05-04: add company_name facet",
        "fields": [
            {"name": "company_name", "type": "string", "facet": True, "optional": True},
        ],
    },
]


def run_migrations() -> None:
    client = get_typesense_client()

    for migration in MIGRATIONS:
        collection = migration["collection"]
        description = migration["description"]
        fields = migration["fields"]

        logger.info(f"Применяем миграцию: {description}")

        try:
            client.collections[collection].retrieve()
        except ObjectNotFound:
            logger.error(f"Коллекция '{collection}' не найдена — пропускаем")
            continue

        try:
            client.collections[collection].update({"fields": fields})
            logger.info(
                f"Коллекция '{collection}' обновлена: "
                f"добавлены поля {[f['name'] for f in fields]}"
            )
        except Exception as e:
            # Typesense вернёт ошибку если поле уже существует
            logger.warning(f"Ошибка при обновлении '{collection}': {e}")


if __name__ == "__main__":
    run_migrations()
