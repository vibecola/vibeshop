"""Удаление файлов-сирот из папки mediabucket-files.

Идея: пройти по БД, собрать ВСЕ реально используемые файлы (по всем text/varchar/
jsonb колонкам всех пользовательских схем — включая jsonb-снапшоты заказов),
свести каждую ссылку к токену `папка/uuid` (миниатюра `_thumb.webp` и оригинал
дают ОДИН токен, поэтому пара «оригинал+тумба» удаляется/сохраняется вместе),
затем пройти по файлам на диске: всё, чего нет в наборе ссылок, — сирота.

Матчинг по ключу `<верхняя_папка>/.../<uuid>` (без расширения и без `_thumb`),
поэтому не зависит от формата ссылки в БД: работает и со старым
`/static/mediabucket/products/x.jpg`, и с новым S3-URL
`https://storage.yandexcloud.net/<bucket>/products/x.jpg`. Верхние папки берутся
из самой директории на диске — регэксп сам подстраивается.

Внешние ссылки (например `https://disk.yandex.ru/...`) не содержат ключа под
известной папкой и просто игнорируются.

Использование:
    uv run python -m scripts.cleanup_orphan_media                 # dry-run
    uv run python -m scripts.cleanup_orphan_media --root <путь>   # своя папка
    uv run python -m scripts.cleanup_orphan_media --apply         # удалить сирот
"""
import argparse
import asyncio
import re
from pathlib import Path

import asyncpg

from app.config import settings

# Расширения медиафайлов, которые обрабатываем на диске и ищем в ссылках.
MEDIA_EXT = ("jpg", "jpeg", "png", "webp", "gif", "bmp", "heic", "mpo")
# Превью любого размера: текущее `_thumb512.webp` и историческое `_thumb.webp`
# (200px, до вынесения размера в ключ). Шаблон, а не литерал, — чтобы очередная
# смена _THUMB_SIZE в app/clients/s3.py не разрывала пару оригинал↔превью.
_THUMB_RE = re.compile(r"_thumb\d*\.webp$")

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


def default_root() -> Path:
    # scripts/[0] -> api-server[1] -> services[2] -> BuildShop[3] / mediabucket-files
    return Path(__file__).resolve().parents[3] / "mediabucket-files"


def top_folders(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def token_of(rel_path: str) -> str:
    """Свести относительный путь/ссылку к ключу `папка/.../uuid` (lower, без
    расширения и без `_thumb`). Оригинал и его миниатюра дают один токен."""
    p = rel_path.lower().replace("\\", "/")
    thumb = _THUMB_RE.search(p)
    if thumb:
        return p[: thumb.start()]
    base, dot, ext = p.rpartition(".")
    if dot and ext in MEDIA_EXT:
        return base
    return p


def build_pattern(folders: list[str]) -> re.Pattern:
    """Регэксп, ловящий `/<папка>/.../<файл>.<ext>` в любом тексте/URL/JSON.
    Обязательный ведущий `/` и известная папка исключают ложные совпадения
    внутри обычного текста."""
    alt = "|".join(re.escape(f) for f in folders)
    ext = "|".join(MEDIA_EXT)
    return re.compile(
        rf'/((?:{alt})/[^\s"\'\\)]+?\.(?:{ext}))',
        re.IGNORECASE,
    )


async def collect_referenced(conn: asyncpg.Connection, pattern: re.Pattern,
                             folders: list[str]) -> set[str]:
    """Собрать токены всех файлов, на которые ссылается БД."""
    # SQL-фильтр строк, чтобы не тащить весь текст: та же логика, POSIX ERE.
    alt = "|".join(folders)
    ext = "|".join(MEDIA_EXT)
    sql_re = rf'/({alt})/[^[:space:]"\']+\.({ext})'
    referenced: set[str] = set()
    for r in await conn.fetch(_COLUMNS_SQL):
        sch, tbl, col, dtype = (r["table_schema"], r["table_name"],
                                r["column_name"], r["data_type"])
        c = f'"{col}"'
        expr = f"{c}::text" if dtype == "jsonb" else c
        q = f'"{sch}"."{tbl}"'
        rows = await conn.fetch(
            f"SELECT {expr} AS v FROM {q} WHERE {expr} ~* $1", sql_re)
        hits = 0
        for row in rows:
            for m in pattern.findall(row["v"] or ""):
                referenced.add(token_of(m))
                hits += 1
        if hits:
            print(f"  ref {sch}.{tbl}.{col} ({dtype}): {hits} ссылок")
    return referenced


def scan_disk(root: Path, folders: list[str],
              referenced: set[str]) -> tuple[list[Path], dict]:
    """Вернуть список файлов-сирот и статистику по верхним папкам."""
    orphans: list[Path] = []
    stats: dict[str, dict] = {f: {"total": 0, "orphan": 0} for f in folders}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        top = rel.split("/", 1)[0]
        st = stats.setdefault(top, {"total": 0, "orphan": 0})
        st["total"] += 1
        if token_of(rel) not in referenced:
            orphans.append(path)
            st["orphan"] += 1
    return orphans, stats


def human(n: int) -> str:
    x = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if x < 1024 or unit == "TB":
            return f"{x:.1f} {unit}"
        x /= 1024
    return f"{x:.1f} TB"


async def run(root: Path, apply: bool, out: Path, force: bool,
              dsn: str | None) -> None:
    if not root.is_dir():
        raise SystemExit(f"Папка не найдена: {root}")
    folders = top_folders(root)
    if not folders:
        raise SystemExit(f"В {root} нет подпапок")
    dsn = dsn or settings.database_dsn
    print(f"Папка:   {root}")
    print(f"Верхние папки: {', '.join(folders)}")
    print(f"База:    {dsn.rsplit('@', 1)[-1]}")

    pattern = build_pattern(folders)
    conn = await asyncpg.connect(dsn)
    try:
        print("Сканирую ссылки в БД...")
        referenced = await collect_referenced(conn, pattern, folders)
    finally:
        await conn.close()
    print(f"Уникальных используемых файлов в БД: {len(referenced)}")

    if not referenced and not force:
        raise SystemExit(
            "ОТКАЗ: в БД не найдено ни одной ссылки — похоже на ошибку "
            "подключения/схемы. Проверьте БД. Для форса: --force.")

    orphans, stats = scan_disk(root, folders, referenced)
    total_files = sum(s["total"] for s in stats.values())
    total_bytes = sum(p.stat().st_size for p in orphans)

    print("\n--- по папкам (всего / сирот) ---")
    for f in sorted(stats):
        s = stats[f]
        print(f"  {f:<20} {s['total']:>7} / {s['orphan']:>7}")
    print(f"\nВсего файлов:  {total_files}")
    print(f"Файлов-сирот:  {len(orphans)}  ({human(total_bytes)})")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(p.relative_to(root).as_posix() for p in orphans),
        encoding="utf-8")
    print(f"Список сирот записан: {out}")

    if not apply:
        print("\nDRY-RUN — ничего не удалено. Для удаления добавьте --apply")
        return

    deleted = errors = 0
    for p in orphans:
        try:
            p.unlink()
            deleted += 1
        except OSError as e:
            errors += 1
            print(f"  ошибка удаления {p}: {e}")
    print(f"\nУдалено: {deleted}, ошибок: {errors}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=default_root(),
                    help="папка mediabucket-files (по умолчанию рядом с BuildShop)")
    ap.add_argument("--apply", action="store_true", help="удалить сирот")
    ap.add_argument("--out", type=Path,
                    default=default_root().parent / "orphan_media.txt",
                    help="файл со списком сирот")
    ap.add_argument("--force", action="store_true",
                    help="не отказываться при пустом наборе ссылок")
    ap.add_argument("--dsn", default=None,
                    help="строка подключения к БД (перекрывает конфиг); "
                         "напр. postgresql://user:pass@host:5432/buildshop_db")
    a = ap.parse_args()
    asyncio.run(run(a.root.resolve(), a.apply, a.out.resolve(), a.force, a.dsn))


if __name__ == "__main__":
    main()
