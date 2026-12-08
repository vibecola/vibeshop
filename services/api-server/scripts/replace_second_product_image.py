"""Заменить ВТОРУЮ фотографию товаров компании файлами из папки.

Раскладка входной папки: первый слой каталогов значения не имеет, значение имеет
только имя файла — это SKU товара. Файлы вида `i1.jpg`, `i2.jpg`, ... — интерьерные
кадры, они игнорируются.

    <root>/
        99046294/
            99046302.jpg   <- SKU 99046302, станет вторым фото этого товара
            99046303.jpg
            i1.jpg         <- игнорируется
            i2.jpg

По умолчанию — просмотр: ни одного байта в S3, ни одной строки в БД.

    uv run python -m scripts.replace_second_product_image \
        --root "Для Благоустройства (белый фон)"

Применить:

    uv run python -m scripts.replace_second_product_image \
        --root "Для Благоустройства (белый фон)" --apply

Перед заменой (в том числе в режиме просмотра) текущие ссылки заменяемых фото
складываются в JSON — `backups/replace_image_<company>_<timestamp>.json`, путь
переопределяется через `--backup`. Вернуть всё как было:

    uv run python -m scripts.replace_second_product_image \
        --restore backups/replace_image_12_20260803_120000.json --apply

Прод по умолчанию: БД 127.0.0.1:6533 (проброшенный порт), бакет S3 —
`blagoustroymedia` (боевой). Пароль/ключи берутся из BuildShop/secrets/, как и у
сервиса. ENV выставляется в нейтральное значение (не `dev` и не `production`):
при `dev` конфиг запрещает боевой бакет, при `production` требует CAP-ключи,
которые скрипту не нужны. Любую из этих переменных можно переопределить снаружи.

Typesense трогать не нужно: в документ товара попадает только ПЕРВОЕ фото
(`_PRODUCT_QUERY` в app/typesense/sync.py берёт одно изображение с наименьшим
sort_order), а мы меняем второе.

Старые объекты в S3 не удаляются — ключи контент-адресные и могут быть общими у
нескольких ссылок; сироты чистит отдельный скрипт (scripts/cleanup_orphan_media.py).
"""

import os

# Должно стоять до импорта app.config: настройки читаются один раз при импорте.
os.environ.setdefault("ENV", "maintenance-script")
# Алерты про лимиты обработки картинок адресованы дежурному и отвечают на вопрос
# «кто это сделал»: у пакетного прогона ответ известен заранее, а актора нет
# вовсе («вне запроса»), так что каждый отказ был бы push'ем-шумом в боевой топик.
os.environ.setdefault("NTFY_ENABLED", "false")
os.environ.setdefault("S3_BUCKET", "blagoustroymedia")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "6533")

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from datetime import UTC, datetime  # noqa: E402
from pathlib import Path  # noqa: E402

import asyncpg  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from app.clients.s3 import close_client, init_client, upload_image  # noqa: E402
from app.config import settings  # noqa: E402

# Папка (логический «бакет») внутри S3 — та же, что у загрузки фото товара
# из кабинета, см. _PRODUCT_IMAGE_BUCKET в app/services/products.py.
_S3_FOLDER = "products"
_MAX_FILE_SIZE = 20 * 1024 * 1024  # как _PRODUCT_IMAGE_MAX_SIZE

_INTERIOR_RE = re.compile(r"^i\d+$", re.IGNORECASE)

_CONTENT_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

_PRODUCTS_SQL = """
SELECT id, sku, name
FROM mydb.products
WHERE company_id = $1
  AND deleted_at IS NULL
  AND sku = ANY($2::text[])
"""

_IMAGES_SQL = """
SELECT
    product_id,
    id AS image_id,
    sort_order,
    image_url,
    thumbnail_url,
    row_number() OVER (
        PARTITION BY product_id
        ORDER BY sort_order ASC NULLS LAST, id ASC
    ) AS position
FROM mydb.product_images
WHERE product_id = ANY($1::int[])
ORDER BY product_id, position
"""

# Эмбеддинг привязан к байтам картинки: подменив URL и оставив вектор, мы бы
# отдавали в фото-поиске товар по снимку, которого у него больше нет. NULL в
# обеих колонках — сигнал visual-search/enqueue_missing пересчитать (фильтр там
# по embedding_model IS DISTINCT FROM текущей модели).
_UPDATE_SQL = """
UPDATE mydb.product_images
SET image_url = $2,
    thumbnail_url = $3,
    image_embedding = NULL,
    embedding_model = NULL
WHERE id = $1
"""


@dataclass(frozen=True)
class Job:
    sku: str
    path: Path
    product_id: int
    product_name: str
    image_id: int
    sort_order: int | None
    old_url: str
    old_thumbnail_url: str | None


_RESTORE_SQL = """
UPDATE mydb.product_images
SET image_url = $2,
    thumbnail_url = $3,
    image_embedding = NULL,
    embedding_model = NULL
WHERE id = $1
"""


@dataclass
class Skipped:
    sku: str
    path: Path
    reason: str


def _write_backup(path: Path, company_id: int, position: int, jobs: list[Job]) -> None:
    """Сохранить текущие ссылки заменяемых фото.

    Пишется ДО первой заливки и в режиме просмотра тоже: старые объекты в S3 мы
    не удаляем, поэтому вернуть карточки к прежнему виду можно ровно до тех пор,
    пока известны их адреса, — а после UPDATE взять их будет уже неоткуда.
    """
    payload = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "company_id": company_id,
        "position": position,
        "s3_bucket": settings.S3_BUCKET,
        "database": f"{settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}",
        "items": [
            {
                "image_id": job.image_id,
                "product_id": job.product_id,
                "sku": job.sku,
                "sort_order": job.sort_order,
                "image_url": job.old_url,
                "thumbnail_url": job.old_thumbnail_url,
                "source_file": str(job.path),
            }
            for job in jobs
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


async def _restore(conn: asyncpg.Connection, backup_path: Path) -> None:
    """Вернуть ссылки из файла бэкапа.

    Возвращаются только URL: вектор фото-поиска пересчитывается из картинки, а не
    хранится в бэкапе, поэтому он снова сбрасывается в NULL под пересчёт.
    """
    payload = json.loads(backup_path.read_text(encoding="utf-8"))
    items = payload["items"]
    print(f"Бэкап: {backup_path}")
    print(f"  снят: {payload.get('created_at')}")
    print(f"  БД в бэкапе: {payload.get('database')} | сейчас: "
          f"{settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}")
    print(f"  позиций: {len(items)}")

    async with conn.transaction():
        for item in items:
            await conn.execute(
                _RESTORE_SQL, item["image_id"], item["image_url"], item["thumbnail_url"]
            )
    print(f"Готово: восстановлено {len(items)} ссылок.")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Заменить вторую фотографию товаров компании файлами из папки."
    )
    parser.add_argument("--root", type=Path, help="Папка с фотографиями")
    parser.add_argument(
        "--backup",
        type=Path,
        help="Куда сохранить текущие ссылки (по умолчанию backups/"
             "replace_image_<company>_<timestamp>.json)",
    )
    parser.add_argument(
        "--restore",
        type=Path,
        help="Вернуть ссылки из файла бэкапа и выйти. Требует --apply.",
    )
    parser.add_argument("--company-id", type=int, default=12, help="ID компании (по умолчанию 12)")
    parser.add_argument(
        "--position",
        type=int,
        default=2,
        help="Какое по счёту фото заменять (по умолчанию 2 — второе)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Применить изменения. Без флага — только просмотр.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Обработать не больше N товаров (0 — все). Удобно для пробного прогона.",
    )
    parser.add_argument(
        "--preview-limit",
        type=int,
        default=20,
        help="Сколько позиций показать в сводке (по умолчанию 20).",
    )
    return parser.parse_args()


def _scan(root: Path) -> tuple[dict[str, Path], list[Skipped]]:
    """Собрать {sku: файл} из дерева. Возвращает и список пропущенных файлов."""
    if not root.is_dir():
        raise SystemExit(f"Папка не найдена: {root}")

    found: dict[str, Path] = {}
    duplicates: dict[str, list[Path]] = {}
    skipped: list[Skipped] = []

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        stem = path.stem.strip()
        ext = path.suffix.lower()

        if _INTERIOR_RE.match(stem):
            continue  # интерьерный кадр — не SKU
        if ext not in _CONTENT_TYPES:
            skipped.append(Skipped(stem, path, f"неподдерживаемое расширение {ext!r}"))
            continue
        if path.stat().st_size > _MAX_FILE_SIZE:
            skipped.append(Skipped(stem, path, "файл больше 20 МБ"))
            continue

        if stem in found:
            duplicates.setdefault(stem, [found[stem]]).append(path)
            continue
        found[stem] = path

    # Один SKU в двух папках — какой из файлов «правильный», неизвестно, поэтому
    # не берём ни один и показываем оба.
    for sku, paths in duplicates.items():
        found.pop(sku, None)
        for path in paths:
            skipped.append(Skipped(sku, path, "SKU встречается в нескольких файлах"))

    return found, skipped


async def _build_jobs(
    conn: asyncpg.Connection,
    company_id: int,
    position: int,
    files: dict[str, Path],
) -> tuple[list[Job], list[Skipped]]:
    skipped: list[Skipped] = []

    rows = await conn.fetch(_PRODUCTS_SQL, company_id, list(files))
    by_sku: dict[str, list[asyncpg.Record]] = {}
    for row in rows:
        by_sku.setdefault(row["sku"], []).append(row)

    products: dict[str, asyncpg.Record] = {}
    for sku, path in files.items():
        matches = by_sku.get(sku, [])
        if not matches:
            skipped.append(Skipped(sku, path, "товар с таким SKU не найден у компании"))
        elif len(matches) > 1:
            ids = ", ".join(str(m["id"]) for m in matches)
            skipped.append(Skipped(sku, path, f"SKU не уникален: product_id {ids}"))
        else:
            products[sku] = matches[0]

    if not products:
        return [], skipped

    image_rows = await conn.fetch(_IMAGES_SQL, [p["id"] for p in products.values()])
    images: dict[int, list[asyncpg.Record]] = {}
    for row in image_rows:
        images.setdefault(row["product_id"], []).append(row)

    jobs: list[Job] = []
    for sku, product in products.items():
        product_images = images.get(product["id"], [])
        if len(product_images) < position:
            skipped.append(
                Skipped(
                    sku,
                    files[sku],
                    f"у товара {len(product_images)} фото, заменять нечего "
                    f"(нужно минимум {position})",
                )
            )
            continue
        target = product_images[position - 1]
        jobs.append(
            Job(
                sku=sku,
                path=files[sku],
                product_id=product["id"],
                product_name=product["name"],
                image_id=target["image_id"],
                sort_order=target["sort_order"],
                old_url=target["image_url"],
                old_thumbnail_url=target["thumbnail_url"],
            )
        )

    jobs.sort(key=lambda j: j.sku)
    return jobs, skipped


def _print_preview(
    company_name: str,
    company_id: int,
    position: int,
    jobs: list[Job],
    skipped: list[Skipped],
    limit: int,
) -> None:
    print(f"Компания: {company_name} (id={company_id})")
    print(f"Бакет S3: {settings.S3_BUCKET} | папка: {_S3_FOLDER}")
    print(f"БД: {settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}")
    print(f"Заменяем фото №{position}")
    print(f"\nК замене: {len(jobs)}")
    print(f"Пропущено: {len(skipped)}")

    if skipped:
        by_reason: dict[str, list[Skipped]] = {}
        for item in skipped:
            by_reason.setdefault(item.reason, []).append(item)
        print("\nПричины пропуска:")
        for reason, items in sorted(by_reason.items(), key=lambda kv: -len(kv[1])):
            names = ", ".join(i.sku for i in items[:limit])
            suffix = " ..." if len(items) > limit else ""
            print(f"  [{len(items)}] {reason}: {names}{suffix}")

    if not jobs:
        return

    print(f"\nПервые {min(limit, len(jobs))} замен:")
    for job in jobs[:limit]:
        print(f"\n[{job.product_id}] SKU {job.sku} — {job.product_name}")
        print(f"  image_id={job.image_id} sort_order={job.sort_order}")
        print(f"  было:  {job.old_url}")
        print(f"  файл:  {job.path}")


async def _apply(conn: asyncpg.Connection, jobs: list[Job]) -> tuple[int, int]:
    """Залить файлы и переписать ссылки. Возвращает (успешно, с ошибкой).

    Каждая позиция обрабатывается отдельно и коммитится сама по себе: одна битая
    картинка из трёхсот не должна откатывать остальные — прогон можно просто
    повторить, он идемпотентен (ключ в S3 = sha256 байт).
    """
    done = 0
    failed = 0
    for index, job in enumerate(jobs, start=1):
        try:
            result = await upload_image(
                job.path.read_bytes(),
                job.path.name,
                _S3_FOLDER,
                _CONTENT_TYPES[job.path.suffix.lower()],
                generate_thumbnail=True,
            )
        except HTTPException as e:
            failed += 1
            print(f"  [{index}/{len(jobs)}] SKU {job.sku}: ошибка загрузки — {e.detail}")
            continue
        except Exception as e:  # noqa: BLE001 — прогон не должен падать целиком
            failed += 1
            print(f"  [{index}/{len(jobs)}] SKU {job.sku}: ошибка загрузки — {e}")
            continue

        image_url = result["public_url"]
        thumbnail_url = result["variants"].get("thumbnail")
        await conn.execute(_UPDATE_SQL, job.image_id, image_url, thumbnail_url)
        done += 1
        print(f"  [{index}/{len(jobs)}] SKU {job.sku} -> image_id={job.image_id} {image_url}")

    return done, failed


async def _run(args: argparse.Namespace) -> None:
    if args.position < 1:
        raise SystemExit("--position должен быть >= 1")
    if args.preview_limit < 0:
        raise SystemExit("--preview-limit не может быть отрицательным")

    if args.restore:
        if not args.apply:
            raise SystemExit("--restore меняет БД, добавьте --apply")
        conn = await asyncpg.connect(settings.database_dsn)
        try:
            await _restore(conn, args.restore)
        finally:
            await conn.close()
        return

    if not args.root:
        raise SystemExit("нужен --root (или --restore для отката)")

    files, skipped_files = _scan(args.root)
    if not files:
        raise SystemExit("В папке не найдено ни одного файла с именем-SKU")

    conn = await asyncpg.connect(settings.database_dsn)
    try:
        company = await conn.fetchrow(
            "SELECT id, name FROM mydb.companies WHERE id = $1 AND deleted_at IS NULL",
            args.company_id,
        )
        if not company:
            raise SystemExit(f"Компания id={args.company_id} не найдена")

        jobs, skipped_db = await _build_jobs(conn, args.company_id, args.position, files)
        skipped = skipped_files + skipped_db

        if args.limit > 0:
            jobs = jobs[: args.limit]

        _print_preview(
            company["name"], args.company_id, args.position, jobs, skipped, args.preview_limit
        )

        if not jobs:
            print("\nНечего применять.")
            return

        backup_path = args.backup or Path("backups") / (
            f"replace_image_{args.company_id}_"
            f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )
        _write_backup(backup_path, args.company_id, args.position, jobs)
        print(f"\nТекущие ссылки сохранены: {backup_path.resolve()}")
        print(
            "Откат: uv run python -m scripts.replace_second_product_image "
            f'--restore "{backup_path}" --apply'
        )

        if not args.apply:
            print("\nРежим просмотра: S3 и БД не тронуты. Для применения добавьте --apply.")
            return

        print(f"\nПрименяю {len(jobs)} замен...")
        await init_client()
        try:
            done, failed = await _apply(conn, jobs)
        finally:
            await close_client()

        print(f"\nГотово: заменено {done}, с ошибкой {failed}.")
        print(
            "Typesense не обновлялся — в документ товара попадает только первое фото.\n"
            "Эмбеддинги заменённых фото сброшены; пересчёт — "
            "services/visual-search/scripts/enqueue_missing.py."
        )
    finally:
        await conn.close()


def main() -> None:
    asyncio.run(_run(_parse_args()))


if __name__ == "__main__":
    main()
