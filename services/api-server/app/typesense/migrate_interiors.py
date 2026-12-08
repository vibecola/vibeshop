"""
Миграция коллекции projects в Typesense.

Удаляет старую коллекцию (если существует) и создаёт новую с обновлённой схемой.
Затем выполняет переиндексацию.

Запуск: uv run python -m app.typesense.migrate_projects
"""
import asyncio
import sys

from app.database import connect_db
from app.typesense.client import get_typesense_client
from app.typesense.reindex import reindex_projects
from app.typesense.setup_collections import COLLECTIONS
from app.utils.logging import get_logger

logger = get_logger("typesense.migrate_projects")


async def migrate_projects() -> None:
    """
    Выполняет миграцию коллекции projects:
    1. Удаляет коллекцию, если существует
    2. Создаёт новую с обновлённой схемой
    3. Переиндексирует проекты из PostgreSQL
    """
    client = get_typesense_client()

    # Получаем схему коллекции projects из COLLECTIONS
    project_schema = None
    for schema in COLLECTIONS:
        if schema["name"] == "projects":
            project_schema = schema
            break

    if project_schema is None:
        logger.error("Коллекция 'projects' не найдена в COLLECTIONS")
        sys.exit(1)

    # Шаг 1: Удаляем коллекцию, если существует
    try:
        client.collections["projects"].delete()
        logger.info("Коллекция 'projects' удалена")
    except Exception as e:
        # Коллекция может не существовать — это нормально
        logger.debug(f"При удалении коллекции: {e}")

    # Шаг 2: Создаём коллекцию заново
    try:
        client.collections.create(project_schema)
        logger.info("Коллекция 'projects' создана с обновлённой схемой")
    except Exception as e:
        logger.error(f"Ошибка при создании коллекции: {e}")
        sys.exit(1)

    # Шаг 3: Переиндексируем проекты
    try:
        pool = await connect_db()
        try:
            ok, errors = await reindex_projects(pool)
            logger.info(f"Переиндексация завершена: {ok} успешно, {errors} ошибок")
        finally:
            await pool.close()
    except Exception as e:
        logger.error(f"Ошибка при переиндексации: {e}")
        sys.exit(1)

    logger.info("Миграция коллекции 'projects' успешно завершена")


if __name__ == "__main__":
    asyncio.run(migrate_projects())
