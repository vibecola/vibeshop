"""Поиск «битых» ссылок на медиа: строк в БД, указывающих на несуществующий
объект в S3.

Обратная задача к scripts/cleanup_orphan_media.py (тот ищет файлы на диске,
на которые никто не ссылается). Здесь наоборот: пройти по БД, собрать все
ссылки на наш S3-бакет (товары, проекты-«идеи», специалисты, компании, ИИ-фото
и т.д. — по всем text/varchar/jsonb колонкам всех пользовательских схем),
и для каждой уникальной ссылки сделать HEAD в S3. Ссылка, для которой объекта
нет, — «висячая» (ссылается в пустоту).

Считаются только ссылки на НАШ бакет (URL начинается с settings.S3_PUBLIC_BASE).
Внешние ссылки (disk.yandex.ru, payment_url эквайринга, source_url провайдера
ИИ-генерации и т.п.) не наши — их существование не проверяем, они пропускаются.

Только чтение: скрипт ничего не меняет ни в БД, ни в S3. На выходе — отчёт
и файл со списком битых ссылок (schema.table.column + URL).

Использование:
    uv run python -m scripts.check_dangling_media                    # проверить всё
    uv run python -m scripts.check_dangling_media --concurrency 50   # больше HEAD-ов параллельно
    uv run python -m scripts.check_dangling_media --out broken.txt   # куда писать список
    uv run python -m scripts.check_dangling_media --dsn postgresql://user:pass@host:5432/db
"""
import argparse
import asyncio
import re
from pathlib import Path

import asyncpg

from app.clients import s3
from app.config import settings

# Колонки-кандидаты: любые текстовые/jsonb поля всех пользовательских схем.
# URL нашего бакета вычленяем регэкспом уже из значения, поэтому не гадаем по
# именам колонок — ловим все реальные ссылки, включая jsonb-снапшоты заказов.
_COLUMNS_SQL = """
SELECT c.table_schema, c.table_name, c.column_name, c.data_type
FROM information_schema.columns c
JOIN information_schema.tables t
  ON t.table_schema=c.table_schema AND t.table_name=c.table_name
 AND t.table_type='BASE TABLE'
WHERE c.table_schema NOT IN ('pg_catalog','information_schema')
  AND c.data_type IN ('text','character varying','jsonb')
  AND c.is_generated = 'NEVER'
ORDER BY c.table_schema, c.table_name, c.column_name
"""


def build_pattern() -> re.Pattern:
    """Регэксп, вычленяющий полный URL нашего S3-бакета из любого текста/JSON."""
    base = re.escape(settings.S3_PUBLIC_BASE)
    # После префикса — путь до первого пробела/кавычки/скобки/бэкслэша.
    return re.compile(rf'{base}/[^\s"\'\\)]+', re.IGNORECASE)


async def collect_references(
    conn: asyncpg.Connection, pattern: re.Pattern
) -> dict[str, list[str]]:
    """Собрать все ссылки на наш бакет: {url: [где встречается, ...]}."""
    # SQL-фильтр строк по подстроке публичного префикса — чтобы не тащить
    # весь текст каждой таблицы, а только строки с потенциальной ссылкой.
    like = f"%{settings.S3_PUBLIC_BASE}/%"
    refs: dict[str, list[str]] = {}
    for r in await conn.fetch(_COLUMNS_SQL):
        sch, tbl, col, dtype = (r["table_schema"], r["table_name"],
                                r["column_name"], r["data_type"])
        c = f'"{col}"'
        expr = f"{c}::text" if dtype == "jsonb" else c
        q = f'"{sch}"."{tbl}"'
        where = expr if dtype != "jsonb" else f"({expr})"
        rows = await conn.fetch(
            f"SELECT {expr} AS v FROM {q} WHERE {where} LIKE $1", like)
        origin = f"{sch}.{tbl}.{col}"
        hits = 0
        for row in rows:
            for url in pattern.findall(row["v"] or ""):
                refs.setdefault(url, []).append(origin)
                hits += 1
        if hits:
            print(f"  ref {origin} ({dtype}): {hits} ссылок")
    return refs


async def head_exists(url: str, sem: asyncio.Semaphore) -> bool:
    """True, если объект существует в S3 (HEAD 200)."""
    async with sem:
        return await s3.get_file_info(url) is not None


async def check_urls(
    urls: list[str], concurrency: int
) -> dict[str, bool]:
    """Проверить существование каждого уникального URL. {url: exists}."""
    sem = asyncio.Semaphore(concurrency)
    results = await asyncio.gather(*(head_exists(u, sem) for u in urls))
    return dict(zip(urls, results))


async def run(dsn: str | None, concurrency: int, out: Path, force: bool,
              bucket: str | None) -> None:
    dsn = dsn or settings.database_dsn
    if bucket:
        # S3_PUBLIC_BASE — property от S3_BUCKET, поэтому и извлечение ссылок из
        # БД, и HEAD в S3 (клиент читает settings.S3_BUCKET на каждый запрос)
        # пойдут по указанному бакету. Ключи/endpoint остаются из конфига.
        settings.S3_BUCKET = bucket
    print(f"База:   {dsn.rsplit('@', 1)[-1]}")
    print(f"Бакет:  {settings.S3_PUBLIC_BASE}")

    pattern = build_pattern()
    conn = await asyncpg.connect(dsn)
    try:
        print("Сканирую ссылки в БД...")
        refs = await collect_references(conn, pattern)
    finally:
        await conn.close()

    unique = sorted(refs)
    total_refs = sum(len(v) for v in refs.values())
    print(f"\nВсего ссылок на бакет: {total_refs}")
    print(f"Уникальных URL:        {len(unique)}")

    if not unique:
        if force:
            print("Ссылок на бакет не найдено — проверять нечего.")
            return
        raise SystemExit(
            "ОТКАЗ: в БД не найдено ни одной ссылки на бакет. Похоже на ошибку "
            "подключения/схемы или неверный S3_BUCKET. Для форса: --force.")

    print(f"Проверяю существование в S3 (concurrency={concurrency})...")
    await s3.init_client()
    try:
        existence = await check_urls(unique, concurrency)
    finally:
        await s3.close_client()

    broken = [u for u in unique if not existence[u]]
    broken_refs = sum(len(refs[u]) for u in broken)

    print(f"\n--- ИТОГ ---")
    print(f"Живых URL:    {len(unique) - len(broken)}")
    print(f"Битых URL:    {len(broken)}  (в {broken_refs} местах БД)")

    if broken:
        out.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        for u in broken:
            # dedup мест на всякий случай (одна колонка может ссылаться дважды)
            for origin in sorted(set(refs[u])):
                lines.append(f"{origin}\t{u}")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nСписок битых ссылок записан: {out}")
        print("\nПримеры (до 20):")
        for line in lines[:20]:
            print(f"  {line}")
    else:
        print("\nБитых ссылок нет — все объекты на месте.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dsn", default=None,
                    help="строка подключения к БД (перекрывает конфиг)")
    ap.add_argument("--concurrency", type=int, default=32,
                    help="сколько HEAD-запросов к S3 параллельно (по умолч. 32)")
    ap.add_argument("--out", type=Path, default=Path("dangling_media.txt"),
                    help="файл со списком битых ссылок (schema.table.column\\tURL)")
    ap.add_argument("--force", action="store_true",
                    help="не отказываться при пустом наборе ссылок")
    ap.add_argument("--bucket", default=None,
                    help="перекрыть S3_BUCKET из конфига (напр. blagoustroymedia "
                         "для прода). endpoint и ключи берутся из конфига")
    a = ap.parse_args()
    asyncio.run(run(a.dsn, a.concurrency, a.out.resolve(), a.force, a.bucket))


if __name__ == "__main__":
    main()
