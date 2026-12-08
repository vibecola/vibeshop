"""
Bootstrap-скрипт: создаёт первого администратора в БД.

Пишет напрямую в PostgreSQL — без HTTP, без открытых эндпоинтов.
Идемпотентен: если пользователь с таким именем уже существует, завершается с exit 0.

Запуск локально:
    uv run python scripts/create_admin.py

Запуск на проде:
    docker compose exec api-server python scripts/create_admin.py

Переменные окружения:
    ADMIN_USERNAME  — имя пользователя (или ввод интерактивно)
    ADMIN_PASSWORD  — пароль (или ввод интерактивно, скрытый ввод)

    DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
    DB_PASSWORD_FILE, DB_USER_FILE, DB_NAME_FILE  — Docker secrets (_FILE-паттерн)
"""

import asyncio
import getpass
import logging
import os
import sys
from pathlib import Path
from urllib.parse import quote

import asyncpg
from argon2 import PasswordHasher

# ---------------------------------------------------------------------------
# Логирование
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("create_admin")

# ---------------------------------------------------------------------------
# Argon2 — те же параметры, что в app/utils/security.py
# ---------------------------------------------------------------------------
_ph = PasswordHasher(
    time_cost=1,
    memory_cost=32768,
    parallelism=2,
)

# ---------------------------------------------------------------------------
# Чтение секретов — воспроизводит паттерн из scripts/migrate.py
# ---------------------------------------------------------------------------
_SECRETS_DIR = Path(__file__).parent.parent.parent.parent / "secrets"

_SECRET_FILES: dict[str, str] = {
    "DB_USER":        "db_user.txt",
    "DB_PASSWORD":    "db_password.txt",
    "DB_NAME":        "db_name.txt",
    "ADMIN_USERNAME": "admin_username.txt",
    "ADMIN_PASSWORD": "admin_password.txt",
}


def _read_secret(env_var: str, file_env_var: str, default: str = "") -> str:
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
        log.error("Пароль базы данных не задан. Укажите DB_PASSWORD или DB_PASSWORD_FILE.")
        sys.exit(1)

    return f"postgresql://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{name}"


# ---------------------------------------------------------------------------
# Получение учётных данных нового администратора
# ---------------------------------------------------------------------------

def _get_credentials() -> tuple[str, str]:
    username = _read_secret("ADMIN_USERNAME", "ADMIN_USERNAME_FILE")
    if not username:
        username = input("Имя пользователя (admin): ").strip()
    if not username:
        log.error("Имя пользователя не задано. Укажите ADMIN_USERNAME, ADMIN_USERNAME_FILE или secrets/admin_username.txt.")
        sys.exit(1)

    password = _read_secret("ADMIN_PASSWORD", "ADMIN_PASSWORD_FILE")
    if not password:
        password = getpass.getpass("Пароль: ")
        confirm = getpass.getpass("Подтвердите пароль: ")
        if password != confirm:
            log.error("Пароли не совпадают.")
            sys.exit(1)
    if not password:
        log.error("Пароль не задан. Укажите ADMIN_PASSWORD, ADMIN_PASSWORD_FILE или secrets/admin_password.txt.")
        sys.exit(1)

    return username, password


# ---------------------------------------------------------------------------
# Основная логика
# ---------------------------------------------------------------------------

async def create_admin() -> None:
    username, password = _get_credentials()
    dsn = _build_dsn()

    try:
        conn = await asyncpg.connect(dsn)
    except Exception as exc:
        log.error("Не удалось подключиться к PostgreSQL: %s", exc)
        sys.exit(1)

    try:
        existing = await conn.fetchval(
            "SELECT id FROM mydb.users WHERE username = $1",
            username,
        )
        if existing:
            log.info("Пользователь '%s' уже существует (id=%d). Ничего не делаю.", username, existing)
            return

        password_hash = _ph.hash(password)

        user_id = await conn.fetchval(
            """
            INSERT INTO mydb.users (username, password_hash, user_type)
            VALUES ($1, $2, 'admin')
            RETURNING id
            """,
            username,
            password_hash,
        )
        log.info("Администратор '%s' создан (id=%d).", username, user_id)

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(create_admin())
