import asyncio
import logging
import sys
from pathlib import Path

import asyncpg

from catalog_importer.backfills import run_backfills
from catalog_importer.config import get_settings

log = logging.getLogger("catalog_importer.migrations")

_ADVISORY_LOCK_ID = 8_303_001
_MIGRATIONS_TABLE = "catalog_import.schema_migrations"


def discover_migrations(migrations_dir: Path) -> list[Path]:
    if not migrations_dir.is_dir():
        raise FileNotFoundError(f"Директория миграций не найдена: {migrations_dir}")
    return sorted(migrations_dir.glob("*.sql"))


async def ensure_migrations_table(conn: asyncpg.Connection) -> None:
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {_MIGRATIONS_TABLE} (
            version     TEXT PRIMARY KEY,
            applied_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )


async def applied_versions(conn: asyncpg.Connection) -> set[str]:
    rows = await conn.fetch(f"SELECT version FROM {_MIGRATIONS_TABLE}")
    return {row["version"] for row in rows}


async def apply_migration(conn: asyncpg.Connection, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    async with conn.transaction():
        await conn.execute(sql)
        await conn.execute(
            f"INSERT INTO {_MIGRATIONS_TABLE} (version) VALUES ($1)",
            path.name,
        )


async def run_migrations(migrations_dir: Path | None = None) -> None:
    settings = get_settings()
    root = Path(__file__).resolve().parents[1]
    migrations_dir = migrations_dir or root / "migrations"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    migration_files = discover_migrations(migrations_dir)
    log.info("Директория миграций: %s", migrations_dir)
    log.info("Найдено миграций: %d", len(migration_files))

    conn = await asyncpg.connect(settings.database_url)
    try:
        await conn.execute(f"SELECT pg_advisory_lock({_ADVISORY_LOCK_ID})")
        try:
            await ensure_migrations_table(conn)
            applied = await applied_versions(conn)
            pending = [path for path in migration_files if path.name not in applied]

            if pending:
                for path in pending:
                    log.info("Применяется миграция: %s", path.name)
                    await apply_migration(conn, path)
                    log.info("Миграция применена: %s", path.name)
            else:
                log.info("Нет миграций для применения.")

            # Бэкфиллы идут после SQL и запускаются всегда: они идемпотентны, а
            # часть из них (нормализация URL фидов) выражается только в Python.
            await run_backfills(conn)
        finally:
            await conn.execute(f"SELECT pg_advisory_unlock({_ADVISORY_LOCK_ID})")
    finally:
        await conn.close()


def main() -> None:
    try:
        asyncio.run(run_migrations())
    except Exception as exc:
        log.error("Ошибка применения миграций: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
