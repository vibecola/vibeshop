import re

import asyncpg
from transliterate import translit


def slugify(text: str) -> str:
    """
    Преобразует текст в slug:
    1. Транслитерация (русский -> английский)
    2. Приведение к нижнему регистру
    3. Замена пробелов и спецсимволов на дефисы
    4. Удаление лишних дефисов
    """
    # Транслитерация
    try:
        text = translit(text, 'ru', reversed=True)
    except Exception:
        pass # Если текст уже на английском или ошибка

    # Приведение к нижнему регистру
    text = text.lower()

    # Замена не буквенно-цифровых символов на дефисы
    text = re.sub(r'[^a-z0-9]+', '-', text)

    # Удаление дефисов в начале и конце
    text = text.strip('-')

    return text

async def generate_unique_slug(
    pool: asyncpg.Pool,
    table_name: str,
    base_text: str,
    slug_field: str = "slug",
    scope: dict | None = None,
    exclude_id: int | None = None,
) -> str:
    """
    Генерирует уникальный slug для заданной таблицы.
    Если slug занят, добавляет суффикс (e.g. table-1, table-2).
    Находит максимальный суффикс за один запрос вместо цикла.
    
    scope: Словарь с дополнительными условиями фильтрации.
           Пример: {"company_id": 5} -> WHERE ... AND company_id = 5
    exclude_id: ID текущей записи, которую не нужно учитывать при обновлении slug.
    """
    base_slug = slugify(base_text)

    extra_query = ""
    extra_values = []

    start_idx = 2  # $1 is base_slug pattern
    if exclude_id is not None:
        extra_query += f" AND id <> ${start_idx}"
        extra_values.append(exclude_id)
        start_idx += 1

    if scope:
        for key, value in scope.items():
            extra_query += f" AND {key} = ${start_idx}"
            extra_values.append(value)
            start_idx += 1

    # Находим максимальный суффикс за один запрос
    query = f"""
        SELECT {slug_field} FROM mydb.{table_name}
        WHERE ({slug_field} = $1 OR {slug_field} LIKE $1 || '-%%')
        {extra_query}
        ORDER BY LENGTH({slug_field}) DESC, {slug_field} DESC
        LIMIT 1
    """
    existing = await pool.fetchval(query, base_slug, *extra_values)

    if not existing:
        return base_slug

    if existing == base_slug:
        return f"{base_slug}-1"

    # Извлекаем числовой суффикс
    suffix = existing[len(base_slug) + 1:]
    try:
        return f"{base_slug}-{int(suffix) + 1}"
    except ValueError:
        return f"{base_slug}-1"
