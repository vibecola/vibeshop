#!/usr/bin/env python3
"""
Загружает фото товаров из локальной папки в MediaBucket и обновляет ссылки в БД.

Структура папок:
  Для Благоустройства/
    99046294/          <- group_id (productgroup.id)
      99046302.jpg     <- product_id (products.id)
      99046303.jpg     <- product_id (products.id)
      i1.jpg, i2.jpg   <- дополнительные фото (привязываются к первому товару)
"""

import asyncio
import os
from pathlib import Path
from typing import Optional
import sys

# Добавляем api-server в путь
api_server_path = Path(__file__).parent.parent.parent / "api-server"
if not api_server_path.exists():
    api_server_path = Path(__file__).parent.parent.parent / "services" / "api-server"
sys.path.insert(0, str(api_server_path))

os.chdir(api_server_path)

import asyncpg
from app.clients.s3 import init_client, close_client, upload_image
from app.config import settings


async def get_db_pool() -> asyncpg.Pool:
    """Создаёт пул соединений с БД."""
    return await asyncpg.create_pool(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        database=settings.DB_NAME,
        min_size=2,
        max_size=10,
    )


def get_mime_type(file_path: Path) -> str:
    """Определяет MIME type по расширению файла."""
    ext = file_path.suffix.lower()
    mime_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }
    return mime_types.get(ext, "image/jpeg")


async def get_or_create_product_image(
    pool: asyncpg.Pool,
    variant_id: int,
    image_url: str,
    thumbnail_url: Optional[str] = None,
    is_primary: bool = False,
    sort_order: int = 0,
) -> None:
    """
    Добавляет или обновляет запись в product_images.
    Если для товара уже есть фото, добавляет как дополнительное (sort_order++).
    """
    async with pool.acquire() as conn:
        # Проверяем, есть ли уже фото для этого товара
        existing = await conn.fetch(
            """
            SELECT MAX(sort_order) as max_sort FROM mydb.product_images
            WHERE variant_id = $1
            """,
            variant_id,
        )

        max_sort = existing[0]["max_sort"] if existing[0]["max_sort"] is not None else -1
        new_sort_order = max_sort + 1 if not is_primary else sort_order

        # Добавляем новое фото
        await conn.execute(
            """
            INSERT INTO mydb.product_images (variant_id, image_url, thumbnail_url, is_primary, sort_order)
            VALUES ($1, $2, $3, $4, $5)
            """,
            variant_id,
            image_url,
            thumbnail_url,
            is_primary and max_sort == -1,  # первое фото - primary
            new_sort_order,
        )


async def process_folder(
    folder_path: Path,
    pool: asyncpg.Pool,
    group_id: int,
    dry_run: bool = False,
) -> dict:
    """
    Обрабатывает одну папку (группу товаров).

    Returns: словарь со статистикой {"uploaded": int, "failed": int, "skipped": int}
    """
    stats = {"uploaded": 0, "failed": 0, "skipped": 0}

    if not folder_path.is_dir():
        print(f"❌ Папка не найдена: {folder_path}")
        return stats

    # Группируем файлы по product_id
    files_by_product = {}
    numbered_files = []
    unnamed_files = []

    for file_path in sorted(folder_path.glob("*.*")):
        if not file_path.is_file():
            continue

        stem = file_path.stem  # имя без расширения

        # Пытаемся парсить как product_id
        try:
            product_id = int(stem)
            files_by_product.setdefault(product_id, []).append(file_path)
            numbered_files.append(stem)
        except ValueError:
            # Это не число - вероятно дополнительное фото (i1.jpg, i2.jpg и т.д.)
            unnamed_files.append(file_path)

    print(f"\n📁 Обработка папки {folder_path.name} (group_id={group_id})")
    print(f"   Товаров с фото: {len(files_by_product)}")
    print(f"   Дополнительных фото: {len(unnamed_files)}")

    # Обрабатываем файлы товаров (99046302.jpg, 99046303.jpg и т.д.)
    for product_id, files in sorted(files_by_product.items()):
        # Проверяем, существует ли товар в БД
        async with pool.acquire() as conn:
            product = await conn.fetchrow(
                "SELECT id FROM mydb.products WHERE id = $1",
                product_id,
            )

        if not product:
            print(f"   ⚠️  Товар {product_id} не найден в БД - пропускаем")
            stats["skipped"] += len(files)
            continue

        # Загружаем фото для этого товара
        for file_path in files:
            if dry_run:
                print(f"   [DRY] {file_path.name} → {product_id}")
                stats["uploaded"] += 1
                continue

            try:
                # Читаем файл
                with open(file_path, "rb") as f:
                    file_bytes = f.read()

                # Загружаем в MediaBucket
                result = await upload_image(
                    file_bytes=file_bytes,
                    filename=f"{product_id}_{file_path.name}",
                    bucket=f"products/{group_id}",
                    content_type=get_mime_type(file_path),
                    generate_thumbnail=True,
                )

                # Добавляем запись в БД
                await get_or_create_product_image(
                    pool=pool,
                    variant_id=product_id,
                    image_url=result["public_url"],
                    thumbnail_url=result.get("variants", {}).get("thumbnail"),
                )

                print(f"   ✅ {file_path.name} → {product_id}")
                stats["uploaded"] += 1

            except Exception as e:
                print(f"   ❌ Ошибка при загрузке {file_path.name}: {e}")
                stats["failed"] += 1

    # Обрабатываем дополнительные фото (i1.jpg, i2.jpg и т.д.)
    # Привязываем к первому товару если есть, иначе пропускаем
    if unnamed_files and files_by_product:
        first_product_id = min(files_by_product.keys())

        for file_path in unnamed_files:
            if dry_run:
                print(f"   [DRY] {file_path.name} → {first_product_id} (дополнительное)")
                stats["uploaded"] += 1
                continue

            try:
                with open(file_path, "rb") as f:
                    file_bytes = f.read()

                result = await upload_image(
                    file_bytes=file_bytes,
                    filename=f"{first_product_id}_{file_path.name}",
                    bucket=f"products/{group_id}",
                    content_type=get_mime_type(file_path),
                    generate_thumbnail=True,
                )

                await get_or_create_product_image(
                    pool=pool,
                    variant_id=first_product_id,
                    image_url=result["public_url"],
                    thumbnail_url=result.get("variants", {}).get("thumbnail"),
                )

                print(f"   ✅ {file_path.name} → {first_product_id} (дополнительное)")
                stats["uploaded"] += 1

            except Exception as e:
                print(f"   ❌ Ошибка при загрузке {file_path.name}: {e}")
                stats["failed"] += 1
    elif unnamed_files and not files_by_product:
        print(f"   ⚠️  Дополнительные фото найдены, но нет товаров - пропускаем")
        stats["skipped"] += len(unnamed_files)

    return stats


async def main():
    """Главная функция."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--folder",
        default=r"C:\Users\Ruslan\Desktop\BuildShop\services\catalog-importer\Для Благоустройства",
        help="Путь к папке с фото (по умолчанию: папка 'Для Благоустройства')",
    )
    parser.add_argument(
        "--group-id",
        type=int,
        help="Загружать фото только из одной папки (по group_id). Если не указано, обрабатывает все.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Режим пробного запуска - показывает что будет загруженно, но не загружает",
    )

    args = parser.parse_args()

    base_folder = Path(args.folder)

    if not base_folder.exists():
        print(f"❌ Папка не найдена: {base_folder}")
        sys.exit(1)

    print("🚀 Инициализация MediaBucket клиента...")
    await init_client()

    print("🔗 Подключение к БД...")
    pool = await get_db_pool()

    try:
        total_stats = {"uploaded": 0, "failed": 0, "skipped": 0}

        if args.group_id:
            # Обрабатываем одну папку
            folder = base_folder / str(args.group_id)
            stats = await process_folder(folder, pool, args.group_id, dry_run=args.dry_run)
            for key in total_stats:
                total_stats[key] += stats[key]
        else:
            # Обрабатываем все папки
            folders = sorted([f for f in base_folder.iterdir() if f.is_dir()])

            if not folders:
                print(f"⚠️  В папке {base_folder} нет подпапок")
                return

            print(f"📊 Найдено папок: {len(folders)}")

            for folder in folders:
                try:
                    group_id = int(folder.name)
                    stats = await process_folder(folder, pool, group_id, dry_run=args.dry_run)
                    for key in total_stats:
                        total_stats[key] += stats[key]
                except ValueError:
                    print(f"⚠️  Папка '{folder.name}' не похожа на group_id - пропускаем")

        # Итоги
        print(f"\n{'='*50}")
        print(f"📈 ИТОГИ:")
        print(f"   ✅ Загруженно: {total_stats['uploaded']}")
        print(f"   ❌ Ошибок: {total_stats['failed']}")
        print(f"   ⏭️  Пропущено: {total_stats['skipped']}")

        if args.dry_run:
            print(f"\n💡 Это режим --dry-run. Чтобы загрузить фото, запустите без этого флага.")

    finally:
        await pool.close()
        await close_client()


if __name__ == "__main__":
    asyncio.run(main())
