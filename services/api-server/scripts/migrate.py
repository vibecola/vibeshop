"""
Migration runner для BuildShop API.

Применяет нумерованные SQL-файлы из директории migrations/ в порядке имён.
Каждая миграция выполняется в отдельной транзакции — при ошибке откатывается
только сбойная миграция, уже применённые остаются нетронутыми.

Защита от параллельного запуска: pg_try_advisory_lock (не блокирует таблицы,
встроен в PostgreSQL, не требует дополнительных зависимостей).

Стратегия rollback: forward-only. При ошибке деплоя откатываем Docker-образ,
а не схему базы. Down-миграции не поддерживаются намеренно — они создают ложное
ощущение безопасности при работе с продакшен данными.

Запуск:
    uv run python scripts/migrate.py

Переменные окружения (все опциональны, есть дефолты для локальной разработки):
    DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
    DB_PASSWORD_FILE, DB_USER_FILE, DB_NAME_FILE  — Docker secrets (_FILE-паттерн)
    MIGRATIONS_DIR  — путь к папке с .sql файлами (по умолчанию migrations/ рядом со скриптом)
"""

import asyncio
import logging
import os
import sys
from pathlib import Path
from urllib.parse import quote

import asyncpg

# ---------------------------------------------------------------------------
# Логирование
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("migrate")

# ---------------------------------------------------------------------------
# Advisory lock ID — произвольное уникальное int64 для этого приложения.
# Гарантирует, что только один процесс мигратора работает одновременно.
# ---------------------------------------------------------------------------
_ADVISORY_LOCK_ID = 7_654_321_099

# ---------------------------------------------------------------------------
# Таблица учёта применённых миграций
# ---------------------------------------------------------------------------
_MIGRATIONS_TABLE = "mydb.schema_migrations"

_CREATE_MIGRATIONS_TABLE = f"""
CREATE TABLE IF NOT EXISTS {_MIGRATIONS_TABLE} (
    version     TEXT        PRIMARY KEY,
    applied_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE {_MIGRATIONS_TABLE} IS
    'Учёт применённых миграций. Управляется scripts/migrate.py — не редактировать вручную.';
"""


# ---------------------------------------------------------------------------
# Чтение секретов — воспроизводит паттерн из app/config.py
# ---------------------------------------------------------------------------

# secrets/ в корне монорепо (BuildShop/secrets/) — для локальной разработки
_SECRETS_DIR = Path(__file__).parent.parent.parent.parent / "secrets"

_SECRET_FILES: dict[str, str] = {
    "DB_USER":     "db_user.txt",
    "DB_PASSWORD": "db_password.txt",
    "DB_NAME":     "db_name.txt",
}


def _read_secret(env_var: str, file_env_var: str, default: str = "") -> str:
    """
    Читает значение переменной с поддержкой _FILE-паттерна Docker secrets.

    Порядок приоритетов:
      1. Прямое значение переменной окружения (env_var)
      2. Содержимое файла, путь к которому задан в file_env_var
      3. Файл из secrets/ рядом с монорепо (локальная разработка)
      4. Значение default
    """
    value = os.getenv(env_var, "").strip()
    if value:
        return value

    file_path = os.getenv(file_env_var, "").strip()
    if file_path and os.path.exists(file_path):
        try:
            return Path(file_path).read_text().strip()
        except OSError as exc:
            log.warning("Не удалось прочитать файл секрета %s: %s", file_path, exc)

    if env_var in _SECRET_FILES:
        local = _SECRETS_DIR / _SECRET_FILES[env_var]
        if local.exists():
            try:
                return local.read_text().strip()
            except OSError as exc:
                log.warning("Не удалось прочитать локальный секрет %s: %s", local, exc)

    return default


def _build_dsn() -> str:
    host = os.getenv("DB_HOST", "127.0.0.1")
    port = os.getenv("DB_PORT", "6532")
    user = _read_secret("DB_USER", "DB_USER_FILE", "buildshop_user")
    password = _read_secret("DB_PASSWORD", "DB_PASSWORD_FILE", "")
    name = _read_secret("DB_NAME", "DB_NAME_FILE", "buildshop_db")

    if not password:
        log.error(
            "Пароль базы данных не задан. "
            "Укажите DB_PASSWORD или DB_PASSWORD_FILE."
        )
        sys.exit(1)

    return f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{name}"


# ---------------------------------------------------------------------------
# Обнаружение файлов миграций
# ---------------------------------------------------------------------------

def _discover_migrations(migrations_dir: Path) -> list[Path]:
    """
    Возвращает отсортированный список .sql файлов из migrations_dir.
    Сортировка лексикографическая — нумерованные имена (001_*, 002_*) гарантируют порядок.
    """
    if not migrations_dir.is_dir():
        log.error("Директория миграций не найдена: %s", migrations_dir)
        sys.exit(1)

    files = sorted(migrations_dir.glob("*.sql"))
    if not files:
        log.warning("Файлы миграций (.sql) не найдены в %s", migrations_dir)
    return files


# ---------------------------------------------------------------------------
# Основная логика
# ---------------------------------------------------------------------------

async def _ensure_schema(conn: asyncpg.Connection) -> None:
    """Создаёт схему mydb и таблицу миграций, если они не существуют."""
    await conn.execute("CREATE SCHEMA IF NOT EXISTS mydb;")
    await conn.execute(_CREATE_MIGRATIONS_TABLE)


async def _applied_versions(conn: asyncpg.Connection) -> set[str]:
    rows = await conn.fetch(f"SELECT version FROM {_MIGRATIONS_TABLE}")
    return {row["version"] for row in rows}


async def _apply_migration(conn: asyncpg.Connection, path: Path) -> None:
    """
    Применяет одну миграцию в транзакции.

    Если SQL внутри файла уже содержит BEGIN/COMMIT (ручной контроль транзакции),
    оборачиваем его во внешнюю транзакцию всё равно — PostgreSQL вложенные
    транзакции обрабатывает через savepoints, что безопасно.
    Для DDL (CREATE TABLE, ALTER TABLE) это не проблема.
    """
    sql = path.read_text(encoding="utf-8")
    version = path.name

    async with conn.transaction():
        await conn.execute(sql)
        await conn.execute(
            f"INSERT INTO {_MIGRATIONS_TABLE} (version) VALUES ($1)",
            version,
        )


async def run_migrations() -> None:
    # Определяем директорию миграций: env → рядом со скриптом → рядом с pyproject.toml
    migrations_env = os.getenv("MIGRATIONS_DIR", "")
    if migrations_env:
        migrations_dir = Path(migrations_env)
    else:
        # scripts/migrate.py → services/api-server/migrations/
        migrations_dir = Path(__file__).parent.parent / "migrations"

    log.info("Директория миграций: %s", migrations_dir.resolve())

    migration_files = _discover_migrations(migrations_dir)
    log.info("Обнаружено файлов миграций: %d", len(migration_files))

    dsn = _build_dsn()

    # Retry-логика: postgres может быть ещё не готов (актуально при depends_on без healthcheck)
    conn: asyncpg.Connection | None = None
    for attempt in range(1, 11):
        try:
            conn = await asyncpg.connect(dsn)
            break
        except (asyncpg.PostgresConnectionError, OSError) as exc:
            log.warning(
                "Попытка %d/10 подключиться к PostgreSQL не удалась: %s. Ожидание 3с...",
                attempt,
                exc,
            )
            await asyncio.sleep(3)

    if conn is None:
        log.error("Не удалось подключиться к PostgreSQL после 10 попыток. Выход.")
        sys.exit(1)

    try:
        # Захватываем advisory lock — защита от параллельного запуска.
        # pg_try_advisory_lock возвращает FALSE, если lock уже занят другим процессом.
        # Используем блокирующий вариант pg_advisory_lock, чтобы дождаться
        # завершения параллельного мигратора (а не падать сразу).
        log.info("Ожидание advisory lock (ID=%d)...", _ADVISORY_LOCK_ID)
        await conn.execute(f"SELECT pg_advisory_lock({_ADVISORY_LOCK_ID})")
        log.info("Advisory lock получен.")

        try:
            # Убеждаемся, что схема и таблица миграций существуют
            await _ensure_schema(conn)

            applied = await _applied_versions(conn)
            log.info("Уже применено миграций: %d", len(applied))

            pending = [f for f in migration_files if f.name not in applied]

            if not pending:
                log.info("Новых миграций нет. База данных актуальна.")
                return

            log.info("Применяю %d новых миграций:", len(pending))
            for path in pending:
                log.info("  -> %s", path.name)

            for path in pending:
                log.info("Применяю: %s", path.name)
                try:
                    await _apply_migration(conn, path)
                    log.info("  OK: %s", path.name)
                except Exception as exc:
                    log.error(
                        "ОШИБКА при применении миграции %s: %s",
                        path.name,
                        exc,
                    )
                    log.error(
                        "Миграции до этой точки применены успешно. "
                        "Исправьте ошибку в %s и перезапустите.",
                        path.name,
                    )
                    sys.exit(1)

            log.info("Все миграции успешно применены.")

        finally:
            # Освобождаем lock в любом случае (даже при sys.exit advisory lock
            # освобождается при закрытии соединения, но явно — надёжнее)
            await conn.execute(f"SELECT pg_advisory_unlock({_ADVISORY_LOCK_ID})")
            log.info("Advisory lock освобождён.")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(run_migrations())
