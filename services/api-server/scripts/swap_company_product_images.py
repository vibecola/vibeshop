"""Поменять местами первые две фотографии у товаров компании.

По умолчанию скрипт работает в режиме просмотра и ничего не меняет:

    uv run python -m scripts.swap_company_product_images --company-id 12

Для применения:

    uv run python -m scripts.swap_company_product_images --company-id 12 --apply

`--skip-first-in-group` пропускает первый товар каждой группы вариаций
(`mydb.productgroup`) и переставляет фото только у остальных. Первый — это товар
с наименьшим `id` среди неудалённых товаров группы: так группа сортируется в
выдаче (`ORDER BY p.id` в `get_by_product_group`/`get_siblings`), поэтому
«первый» здесь — тот же товар, которого пользователь видит первым.

    uv run python -m scripts.swap_company_product_images \
        --company-id 12 --skip-first-in-group --apply --sync-typesense

Typesense обновлять НУЖНО: в документ товара попадает только первое фото
(`_PRODUCT_QUERY` берёт изображение с наименьшим `sort_order`), а меняем мы
именно его — без `--sync-typesense` в поиске останутся старые обложки.

Прод по умолчанию, как в `replace_second_product_image.py`: БД 127.0.0.1:6533 —
проброшенный порт боевого Postgres (`ssh -L 6533:localhost:6533 <сервер>`),
пароль из BuildShop/secrets/. `--sync-typesense` идёт в TYPESENSE_HOST:PORT,
дефолт 127.0.0.1:8108 — боевой Typesense слушает 127.0.0.1:8108 на сервере,
так что нужен второй туннель (`ssh -L 8108:localhost:8108 <сервер>`) и боевой
TYPESENSE_API_KEY; иначе обложки уедут в локальный индекс. Любую переменную
можно переопределить снаружи, для локального прогона: `DB_PORT=6532`.

Перед изменениями скрипт печатает, в какую БД и в какой Typesense он смотрит.
"""

import os

# Должно стоять до импорта app.config: настройки читаются один раз при импорте.
# ENV намеренно нейтральный (не `dev` и не `production`): dev-ветка запрещает
# боевые ресурсы, production требует ключей, которые скрипту не нужны.
os.environ.setdefault("ENV", "maintenance-script")
os.environ.setdefault("DB_HOST", "127.0.0.1")
os.environ.setdefault("DB_PORT", "6533")

import argparse  # noqa: E402
import asyncio  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import asyncpg  # noqa: E402

from app.config import settings  # noqa: E402
from app.typesense.sync import fetch_and_upsert_product  # noqa: E402

_FIRST_TWO_SQL = """
WITH company_products AS (
    SELECT
        p.id,
        p.name,
        p.group_id,
        row_number() OVER (PARTITION BY p.group_id ORDER BY p.id) AS group_position
    FROM mydb.products p
    WHERE p.company_id = $1
      AND p.deleted_at IS NULL
), ranked AS (
    SELECT
        p.id AS product_id,
        p.name AS product_name,
        p.group_id,
        p.group_position,
        pi.id AS image_id,
        pi.sort_order,
        pi.image_url,
        row_number() OVER (
            PARTITION BY p.id
            ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
        ) AS position
    FROM company_products p
    JOIN mydb.product_images pi ON pi.product_id = p.id
)
SELECT product_id, product_name, group_id, group_position,
       image_id, sort_order, image_url, position
FROM ranked
WHERE position <= 2
ORDER BY group_id, product_id, position
"""

_UPDATE_SQL = """
UPDATE mydb.product_images AS pi
SET sort_order = CASE
    WHEN pi.id = $2 THEN $5::integer
    WHEN pi.id = $4 THEN $3::integer
END
WHERE pi.product_id = $1
  AND pi.id IN ($2, $4)
"""


@dataclass(frozen=True)
class ImagePair:
    product_id: int
    product_name: str
    group_id: int
    first_image_id: int
    first_sort_order: int
    first_url: str
    second_image_id: int
    second_sort_order: int
    second_url: str


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Поменять местами первые две фотографии каждого товара компании."
    )
    parser.add_argument("--company-id", type=int, required=True, help="ID компании")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Применить изменения. Без флага выполняется только просмотр.",
    )
    parser.add_argument(
        "--skip-first-in-group",
        action="store_true",
        help=(
            "Не трогать первый товар каждой группы вариаций "
            "(товар с наименьшим id — он же первый в выдаче группы)."
        ),
    )
    parser.add_argument(
        "--sync-typesense",
        action="store_true",
        help="После commit обновить затронутые товары в Typesense.",
    )
    parser.add_argument(
        "--preview-limit",
        type=int,
        default=20,
        help="Сколько пар показать в сводке (по умолчанию 20).",
    )
    return parser.parse_args()


def _build_pairs(
    rows: list[asyncpg.Record], skip_first_in_group: bool = False
) -> tuple[list[ImagePair], list[int], int]:
    by_product: dict[int, list[asyncpg.Record]] = {}
    skipped: set[int] = set()
    for row in rows:
        if skip_first_in_group and row["group_position"] == 1:
            skipped.add(row["product_id"])
            continue
        by_product.setdefault(row["product_id"], []).append(row)

    pairs: list[ImagePair] = []
    ambiguous: list[int] = []
    for product_id, images in by_product.items():
        if len(images) < 2:
            continue
        first, second = images
        if first["sort_order"] is None or second["sort_order"] is None:
            ambiguous.append(product_id)
            continue
        if first["sort_order"] == second["sort_order"]:
            ambiguous.append(product_id)
            continue
        pairs.append(
            ImagePair(
                product_id=product_id,
                product_name=first["product_name"],
                group_id=first["group_id"],
                first_image_id=first["image_id"],
                first_sort_order=first["sort_order"],
                first_url=first["image_url"],
                second_image_id=second["image_id"],
                second_sort_order=second["sort_order"],
                second_url=second["image_url"],
            )
        )
    return pairs, ambiguous, len(skipped)


def _short_url(url: str, limit: int = 80) -> str:
    return url if len(url) <= limit else f"{url[: limit - 3]}..."


def _print_preview(
    company_id: int,
    company_name: str,
    pairs: list[ImagePair],
    ambiguous: list[int],
    skipped_first: int,
    limit: int,
) -> None:
    print(f"БД: {settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}")
    print(f"Компания: {company_name} (id={company_id})")
    print(f"Товаров для перестановки: {len(pairs)}")
    if skipped_first:
        print(f"Пропущено первых товаров групп: {skipped_first}")
    print(f"Пропущено неоднозначных товаров: {len(ambiguous)}")
    if ambiguous:
        shown = ", ".join(map(str, ambiguous[:limit]))
        suffix = " ..." if len(ambiguous) > limit else ""
        print(f"Их product_id: {shown}{suffix}")

    if not pairs:
        return

    print(f"\nПервые {min(limit, len(pairs))} перестановок:")
    for pair in pairs[:limit]:
        print(f"\n[{pair.product_id}] (группа {pair.group_id}) {pair.product_name}")
        print(
            f"  1 -> 2: image_id={pair.first_image_id}, "
            f"sort_order={pair.first_sort_order}, {_short_url(pair.first_url)}"
        )
        print(
            f"  2 -> 1: image_id={pair.second_image_id}, "
            f"sort_order={pair.second_sort_order}, {_short_url(pair.second_url)}"
        )


async def _run(args: argparse.Namespace) -> None:
    if args.sync_typesense and not args.apply:
        raise SystemExit("--sync-typesense можно использовать только вместе с --apply")
    if args.preview_limit < 0:
        raise SystemExit("--preview-limit не может быть отрицательным")

    conn = await asyncpg.connect(settings.database_dsn)
    try:
        company = await conn.fetchrow(
            """
            SELECT id, name
            FROM mydb.companies
            WHERE id = $1 AND deleted_at IS NULL
            """,
            args.company_id,
        )
        if not company:
            raise SystemExit(f"Компания id={args.company_id} не найдена")

        rows = await conn.fetch(_FIRST_TWO_SQL, args.company_id)
        pairs, ambiguous, skipped_first = _build_pairs(rows, args.skip_first_in_group)
        _print_preview(
            args.company_id,
            company["name"],
            pairs,
            ambiguous,
            skipped_first,
            args.preview_limit,
        )

        if not args.apply:
            print("\nРежим просмотра: БД не изменена. Для применения добавьте --apply.")
            return
        if not pairs:
            print("\nНет однозначных пар для изменения.")
            return

        async with conn.transaction():
            for pair in pairs:
                await conn.execute(
                    _UPDATE_SQL,
                    pair.product_id,
                    pair.first_image_id,
                    pair.first_sort_order,
                    pair.second_image_id,
                    pair.second_sort_order,
                )

        print(f"\nГотово: переставлены фотографии у {len(pairs)} товаров.")

        if args.sync_typesense:
            print(
                f"Обновляю затронутые товары в Typesense "
                f"({settings.TYPESENSE_HOST}:{settings.TYPESENSE_PORT})..."
            )
            for pair in pairs:
                await fetch_and_upsert_product(conn, pair.product_id)
            print(f"Typesense: обработано {len(pairs)} товаров.")
        else:
            print(
                "Typesense не обновлялся. Если обложки используются в поисковой выдаче, "
                "повторите запуск с --sync-typesense."
            )
    finally:
        await conn.close()


def main() -> None:
    asyncio.run(_run(_parse_args()))


if __name__ == "__main__":
    main()
