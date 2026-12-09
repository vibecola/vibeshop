from __future__ import annotations

import asyncpg

from catalog_importer.config import Settings


class PostgresStartupError(RuntimeError):
    pass


def postgres_startup_error_message(settings: Settings, exc: Exception) -> str:
    return (
        "Не удалось подключиться к PostgreSQL "
        f"(host={settings.db_host}, port={settings.db_port}, "
        f"db={settings.db_name}, user={settings.db_user}). "
        "Проверьте, что PostgreSQL запущен и переменные DB_HOST/DB_PORT/"
        f"DB_NAME/DB_USER/DB_PASSWORD заданы верно. Причина: {exc}"
    )


async def create_postgres_pool(
    settings: Settings,
    *,
    min_size: int,
    max_size: int,
) -> asyncpg.Pool:
    try:
        return await asyncpg.create_pool(
            settings.database_url,
            min_size=min_size,
            max_size=max_size,
        )
    except (OSError, TimeoutError, asyncpg.PostgresError) as exc:
        raise PostgresStartupError(
            postgres_startup_error_message(settings, exc)
        ) from None
