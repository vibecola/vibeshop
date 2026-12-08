import json

import asyncpg
from fastapi import Request

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("database")


async def get_db_pool(request: Request) -> asyncpg.Pool:
    """Зависимость для получения пула из state приложения"""
    return request.app.state.pool
def _decode_geometry(value: str) -> str:
    """Возвращает WKT как есть — парсинг на стороне запроса через ST_X/ST_Y."""
    return value


async def init_db(conn):
    """Инициализация соединения (регистрация кодеков)"""
    await conn.set_type_codec(
        'jsonb',
        encoder=json.dumps,
        decoder=json.loads,
        schema='pg_catalog'
    )
    # Регистрируем PostGIS-типы чтобы asyncpg не падал на неизвестных OID
    for pg_type in ('geography', 'geometry'):
        try:
            await conn.set_type_codec(
                pg_type,
                encoder=str,
                decoder=_decode_geometry,
                schema='public',
                format='text',
            )
        except asyncpg.exceptions.UndefinedObjectError:
            pass  # PostGIS не установлен

async def connect_db():
    """Подключение к бд.

    С таймаутом на установку соединения, чтобы при недоступной БД (например,
    не запущен PostgreSQL/Docker) приложение падало быстро с понятным логом,
    а не висело бесконечно.
    """
    try:
        p = await asyncpg.create_pool(
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            database=settings.DB_NAME,
            host=settings.DB_HOST,
            port=settings.DB_PORT,
            init=init_db,
            # Тёплых соединений хватает на параллельный залп админ-дашборда:
            # иначе часть запросов ждёт открытия нового соединения (TCP + SCRAM
            # + интроспекция типов в init_db), что через Windows↔Docker даёт
            # сотни мс на первый заход. В проде (api-server в docker-сети рядом
            # с Postgres) открытие дешёвое, но лишние тёплые соединения безвредны.
            min_size=10,
            max_size=20,
            max_inactive_connection_lifetime=300,
            command_timeout=30,
            timeout=10,  # таймаут на установку соединения
        )
    except (OSError, ConnectionError, TimeoutError, asyncpg.PostgresError) as e:
        logger.error(
            f"❌ База данных недоступна ({settings.DB_HOST}:{settings.DB_PORT}, "
            f"db={settings.DB_NAME}). Убедитесь, что PostgreSQL запущен "
            f"(например, `docker compose up -d`). Причина: {e!r}"
        )
        raise

    return p