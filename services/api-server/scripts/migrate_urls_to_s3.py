"""Миграция медиа-ссылок в БД: /static/mediabucket/ -> Yandex S3 URL.

Самообнаруживающий скрипт: сканирует все text/varchar/jsonb колонки base-таблиц
во всех пользовательских схемах и заменяет префикс. Бакет берётся из конфига
(ENV/S3_BUCKET: dev/prod).

ВНИМАНИЕ про --reverse: обратная замена переписывает КАЖДЫЙ URL с префиксом
{S3_PUBLIC_BASE}/ — включая файлы, загруженные напрямую в S3 уже после
переключения. Безопасно только сразу после --apply, до появления новых загрузок.

Использование:
    uv run python -m scripts.migrate_urls_to_s3            # dry-run
    uv run python -m scripts.migrate_urls_to_s3 --apply
    uv run python -m scripts.migrate_urls_to_s3 --apply --reverse

    # прод-бакет явно, не полагаясь на ENV/S3_BUCKET:
    uv run python -m scripts.migrate_urls_to_s3 --bucket blagoustroymedia
"""
import argparse
import asyncio

import asyncpg

from app.config import settings

OLD_PREFIX = "/static/mediabucket/"

_COLUMNS_SQL = """
SELECT c.table_schema, c.table_name, c.column_name, c.data_type,
       c.character_maximum_length
FROM information_schema.columns c
JOIN information_schema.tables t
  ON t.table_schema=c.table_schema AND t.table_name=c.table_name
 AND t.table_type='BASE TABLE'
WHERE c.table_schema NOT IN ('pg_catalog','information_schema')
  AND c.data_type IN ('text','character varying','jsonb')
  AND c.is_generated = 'NEVER'
ORDER BY c.table_schema, c.table_name, c.column_name
"""


def build_replacement(value: str, base: str) -> str:
    """Заменить OLD_PREFIX на base+'/'. Идемпотентно."""
    return value.replace(OLD_PREFIX, base.rstrip("/") + "/")


def _pair(reverse: bool, base: str) -> tuple[str, str]:
    """(что искать, на что менять)."""
    new = base.rstrip("/") + "/"
    return (new, OLD_PREFIX) if reverse else (OLD_PREFIX, new)


def _would_overflow(maxlen: int | None, limit: int | None,
                    old: str, new: str) -> bool:
    """Может ли замена old->new переполнить varchar(limit) при max(length)=maxlen."""
    if limit is None or maxlen is None:
        return False
    return maxlen + len(new) - len(old) > limit


async def _check_varchar_overflow(conn: asyncpg.Connection, old: str,
                                  new: str) -> list[str]:
    """Найти varchar-колонки с лимитом, которые может переполнить замена."""
    offenders: list[str] = []
    for r in await conn.fetch(_COLUMNS_SQL):
        if r["data_type"] != "character varying" or r["character_maximum_length"] is None:
            continue
        sch, tbl, col = r["table_schema"], r["table_name"], r["column_name"]
        q, c = f'"{sch}"."{tbl}"', f'"{col}"'
        maxlen = await conn.fetchval(
            f"SELECT max(length({c})) FROM {q} WHERE {c} LIKE '%'||$1||'%'", old)
        if maxlen is None:
            continue
        if _would_overflow(maxlen, r["character_maximum_length"], old, new):
            name = f"{sch}.{tbl}.{col}"
            offenders.append(name)
            print(f"WARN {name}: varchar({r['character_maximum_length']}), "
                  f"max(length)={maxlen} — замена может переполнить колонку, "
                  f"расширьте её перед миграцией")
    return offenders


async def _process_columns(conn: asyncpg.Connection, old: str, new: str,
                           apply: bool) -> int:
    total = 0
    cols = await conn.fetch(_COLUMNS_SQL)
    for r in cols:
        sch, tbl, col, dtype = (r["table_schema"], r["table_name"],
                                r["column_name"], r["data_type"])
        q = f'"{sch}"."{tbl}"'
        c = f'"{col}"'
        expr = f"{c}::text" if dtype == "jsonb" else c
        cnt = await conn.fetchval(
            f"SELECT count(*) FROM {q} WHERE {expr} LIKE '%'||$1||'%'", old)
        if not cnt:
            continue
        total += cnt
        print(f"{'APPLY' if apply else 'DRY '} {sch}.{tbl}.{col} ({dtype}): {cnt}")
        if apply:
            if dtype == "jsonb":
                await conn.execute(
                    f"UPDATE {q} SET {c}=REPLACE({c}::text,$1,$2)::jsonb "
                    f"WHERE {c}::text LIKE '%'||$1||'%'", old, new)
            else:
                await conn.execute(
                    f"UPDATE {q} SET {c}=REPLACE({c},$1,$2) "
                    f"WHERE {c} LIKE '%'||$1||'%'", old, new)
    return total


async def run(apply: bool, reverse: bool, bucket: str | None = None) -> None:
    bucket = bucket or settings.S3_BUCKET
    base = f"{settings.S3_ENDPOINT.rstrip('/')}/{bucket}"
    old, new = _pair(reverse, base)
    # Печатаем цель до подключения: бакет и БД задаются из разных мест
    # (флаг / конфиг), и промах здесь дороже всего.
    print(f"БД:     {settings.database_dsn.rsplit('@', 1)[-1]}")
    print(f"Бакет:  {bucket}")
    print(f"Замена: {old!r} -> {new!r}")
    conn = await asyncpg.connect(settings.database_dsn)
    try:
        offenders = await _check_varchar_overflow(conn, old, new)
        if apply:
            if offenders:
                raise SystemExit(
                    "ОШИБКА: замена переполнит varchar-колонки: "
                    + ", ".join(offenders)
                    + ". Расширьте колонки (ALTER TABLE ... TYPE text/varchar(N)) "
                      "и запустите снова.")
            async with conn.transaction():
                total = await _process_columns(conn, old, new, apply=True)
        else:
            total = await _process_columns(conn, old, new, apply=False)
    finally:
        await conn.close()
    print(f"--- {'APPLIED' if apply else 'DRY-RUN'} total rows: {total} "
          f"(bucket={bucket}, reverse={reverse}) ---")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true",
                   help="выполнить UPDATE (иначе dry-run)")
    p.add_argument("--reverse", action="store_true",
                   help="обратная замена (откат)")
    p.add_argument("--bucket", default=None,
                   help="целевой S3-бакет (перекрывает конфиг), "
                        "напр. --bucket blagoustroymedia")
    a = p.parse_args()
    asyncio.run(run(apply=a.apply, reverse=a.reverse, bucket=a.bucket))


if __name__ == "__main__":
    main()
