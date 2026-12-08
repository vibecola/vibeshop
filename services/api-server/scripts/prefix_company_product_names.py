"""Добавить префикс к названиям всех товаров компании.

Просмотр без изменений:

    uv run python -m scripts.prefix_company_product_names --company-id 12

Применение с обновлением Typesense:

    uv run python -m scripts.prefix_company_product_names \
        --company-id 12 --apply --sync-typesense
"""

import argparse
import asyncio
from dataclasses import dataclass

import asyncpg

from app.config import settings
from app.typesense.sync import resync_company_products

_MAX_NAME_LENGTH = 255
_PRODUCTS_SQL = """
SELECT id, name
FROM mydb.products
WHERE company_id = $1
  AND deleted_at IS NULL
ORDER BY id
"""
_UPDATE_SQL = """
UPDATE mydb.products AS p
SET name = data.name
FROM unnest($1::int[], $2::text[]) AS data(id, name)
WHERE p.id = data.id
  AND p.company_id = $3
  AND p.deleted_at IS NULL
RETURNING p.id
"""


@dataclass(frozen=True)
class Rename:
    product_id: int
    old_name: str
    new_name: str


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Добавить префикс к названиям товаров компании."
    )
    parser.add_argument("--company-id", type=int, required=True, help="ID компании")
    parser.add_argument(
        "--prefix",
        default="Керамогранит",
        help="Префикс названия (по умолчанию: Керамогранит).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Применить изменения. Без флага выполняется только просмотр.",
    )
    parser.add_argument(
        "--sync-typesense",
        action="store_true",
        help="После commit переиндексировать товары компании в Typesense.",
    )
    parser.add_argument(
        "--preview-limit",
        type=int,
        default=20,
        help="Сколько переименований показать (по умолчанию 20).",
    )
    return parser.parse_args()


def _has_prefix(name: str, prefix: str) -> bool:
    normalized_name = name.lstrip().casefold()
    normalized_prefix = prefix.casefold()
    return (
        normalized_name == normalized_prefix
        or normalized_name.startswith(f"{normalized_prefix} ")
    )


def _build_renames(rows: list[asyncpg.Record], prefix: str) -> list[Rename]:
    renames = []
    for row in rows:
        old_name = row["name"]
        if _has_prefix(old_name, prefix):
            continue
        renames.append(
            Rename(
                product_id=row["id"],
                old_name=old_name,
                new_name=f"{prefix} {old_name.lstrip()}",
            )
        )
    return renames


def _print_preview(
    company_id: int,
    company_name: str,
    prefix: str,
    total: int,
    renames: list[Rename],
    limit: int,
) -> None:
    print(f"Компания: {company_name} (id={company_id})")
    print(f"Префикс: {prefix}")
    print(f"Всего активных товаров: {total}")
    print(f"Уже имеют префикс: {total - len(renames)}")
    print(f"Будут переименованы: {len(renames)}")

    if renames:
        print(f"\nПервые {min(limit, len(renames))} изменений:")
        for item in renames[:limit]:
            print(f"  [{item.product_id}] {item.old_name} -> {item.new_name}")


async def _run(args: argparse.Namespace) -> None:
    prefix = args.prefix.strip()
    if not prefix:
        raise SystemExit("--prefix не может быть пустым")
    if args.preview_limit < 0:
        raise SystemExit("--preview-limit не может быть отрицательным")
    if args.sync_typesense and not args.apply:
        raise SystemExit("--sync-typesense можно использовать только вместе с --apply")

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

        rows = await conn.fetch(_PRODUCTS_SQL, args.company_id)
        renames = _build_renames(rows, prefix)
        _print_preview(
            args.company_id,
            company["name"],
            prefix,
            len(rows),
            renames,
            args.preview_limit,
        )

        too_long = [
            item for item in renames if len(item.new_name) > _MAX_NAME_LENGTH
        ]
        if too_long:
            print(
                f"\nПревышение лимита {_MAX_NAME_LENGTH} символов "
                f"у {len(too_long)} товаров:"
            )
            for item in too_long[: args.preview_limit]:
                print(f"  [{item.product_id}] {len(item.new_name)} символов")
            raise SystemExit("Изменения не применены: сначала сократите эти названия.")

        if not args.apply:
            print("\nРежим просмотра: БД не изменена. Для применения добавьте --apply.")
            return
        if not renames:
            print("\nВсе товары уже имеют указанный префикс.")
            return

        async with conn.transaction():
            updated = await conn.fetch(
                _UPDATE_SQL,
                [item.product_id for item in renames],
                [item.new_name for item in renames],
                args.company_id,
            )
            if len(updated) != len(renames):
                raise RuntimeError(
                    f"Ожидалось обновить {len(renames)} товаров, обновлено {len(updated)}"
                )

        print(f"\nГотово: переименовано {len(updated)} товаров.")

        if args.sync_typesense:
            print("Переиндексирую товары компании в Typesense...")
            await resync_company_products(conn, args.company_id)
            print("Typesense: переиндексация завершена.")
        else:
            print(
                "Typesense не обновлялся. Чтобы названия изменились в поиске, "
                "повторите запуск с --sync-typesense."
            )
    finally:
        await conn.close()


def main() -> None:
    asyncio.run(_run(_parse_args()))


if __name__ == "__main__":
    main()
