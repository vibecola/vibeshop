"""
Скрипт для загрузки фотографий интерьеров в S3
и обновления записей в interior_images.

Использование:
    uv run scripts/seed_interior_images.py

Что делает:
    1. Скачивает бесплатные фото интерьеров (picsum.photos с seed для стабильности)
    2. Загружает их в S3 (папка "interiors")
    3. Удаляет старые записи из interior_images
    4. Вставляет новые записи: 4 фото на каждый интерьер
"""
import asyncio
import io
import os
import random
import sys
from pathlib import Path

# Добавляем корень проекта в path
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import asyncpg
import httpx
from PIL import Image, ImageDraw, ImageFilter

from app.clients.s3 import close_client, init_client, upload_image

# ---------------------------------------------------------------------------
# Конфигурация
# ---------------------------------------------------------------------------
BUCKET = "interiors"
NUM_UNIQUE_PHOTOS = 50  # Сколько уникальных фото скачать
PHOTOS_PER_INTERIOR = 4

# DB config — читаем из secrets (поддержка _FILE-паттерна как в app/config.py)
SECRETS_DIR = PROJECT_ROOT.parent.parent / "secrets"

def _read_secret(env_var: str, file_env_var: str, filename: str, default: str = "") -> str:
    value = os.getenv(env_var, "").strip()
    if value:
        return value
    file_path = os.getenv(file_env_var, "").strip()
    if file_path and os.path.exists(file_path):
        return Path(file_path).read_text().strip()
    path = SECRETS_DIR / filename
    if path.exists():
        return path.read_text().strip()
    return default

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "6532"))
DB_USER = _read_secret("DB_USER", "DB_USER_FILE", "db_user.txt", "buildshop_user")
DB_PASSWORD = _read_secret("DB_PASSWORD", "DB_PASSWORD_FILE", "db_password.txt", "")
DB_NAME = _read_secret("DB_NAME", "DB_NAME_FILE", "db_name.txt", "buildshop_db")

# ---------------------------------------------------------------------------
# Цветовые палитры и стили для генерации красивых интерьерных изображений
# ---------------------------------------------------------------------------
INTERIOR_STYLES = [
    # (название, фон-градиент-начало, фон-градиент-конец, акцент, тёмный пол)
    ("Скандинавский", (245, 243, 240), (230, 225, 218), (180, 160, 140), (120, 110, 100)),
    ("Лофт", (85, 80, 75), (60, 55, 50), (180, 120, 60), (50, 45, 40)),
    ("Минимализм", (250, 250, 250), (235, 235, 235), (30, 30, 30), (200, 200, 200)),
    ("Модерн", (240, 238, 235), (220, 215, 210), (70, 130, 120), (140, 130, 120)),
    ("Классика", (245, 240, 230), (225, 218, 200), (160, 130, 80), (100, 80, 60)),
    ("Прованс", (245, 245, 240), (230, 228, 218), (160, 140, 180), (180, 170, 155)),
    ("Японский", (240, 235, 225), (225, 218, 205), (180, 60, 50), (110, 95, 75)),
    ("Арт-деко", (35, 35, 40), (25, 25, 30), (200, 170, 80), (20, 20, 25)),
    ("Кантри", (240, 232, 220), (220, 210, 195), (140, 100, 60), (120, 90, 55)),
    ("Хай-тек", (230, 235, 240), (210, 215, 225), (0, 150, 200), (90, 95, 100)),
]

ROOM_TYPES = [
    "Гостиная", "Спальня", "Кухня", "Ванная", "Детская",
    "Кабинет", "Прихожая", "Столовая", "Балкон", "Мансарда",
]


def _generate_interior_image(index: int, width: int = 1200, height: int = 800) -> bytes:
    """
    Генерирует красивое изображение-заглушку интерьера.
    Использует градиенты, геометрические формы для имитации комнаты.
    """
    style = INTERIOR_STYLES[index % len(INTERIOR_STYLES)]
    room = ROOM_TYPES[index % len(ROOM_TYPES)]
    style_name, bg_start, bg_end, accent, floor_color = style

    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)

    # Градиентный фон (стена)
    for y in range(height):
        ratio = y / height
        r = int(bg_start[0] + (bg_end[0] - bg_start[0]) * ratio)
        g = int(bg_start[1] + (bg_end[1] - bg_start[1]) * ratio)
        b = int(bg_start[2] + (bg_end[2] - bg_start[2]) * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Пол (нижняя 30%)
    floor_y = int(height * 0.65)
    for y in range(floor_y, height):
        ratio = (y - floor_y) / (height - floor_y)
        darken = 1 - ratio * 0.2
        r = int(floor_color[0] * darken)
        g = int(floor_color[1] * darken)
        b = int(floor_color[2] * darken)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    # Линия соединения стены и пола
    draw.line([(0, floor_y), (width, floor_y)], fill=accent, width=2)

    # Окно (прямоугольник со светлым заполнением)
    rng = random.Random(index)
    win_x = rng.randint(width // 4, width // 2)
    win_y = rng.randint(int(height * 0.08), int(height * 0.15))
    win_w = rng.randint(200, 350)
    win_h = rng.randint(250, 380)
    # Рама
    draw.rectangle([win_x - 5, win_y - 5, win_x + win_w + 5, win_y + win_h + 5], fill=accent)
    # Стекло (светлое)
    light = (220, 235, 250)
    for y2 in range(win_y, win_y + win_h):
        ratio = (y2 - win_y) / win_h
        r = int(light[0] + (200 - light[0]) * ratio * 0.3)
        g = int(light[1] + (220 - light[1]) * ratio * 0.3)
        b = int(light[2] + (240 - light[2]) * ratio * 0.3)
        draw.line([(win_x, y2), (win_x + win_w, y2)], fill=(r, g, b))
    # Перекладина
    mid_x = win_x + win_w // 2
    mid_y = win_y + win_h // 2
    draw.line([(mid_x, win_y), (mid_x, win_y + win_h)], fill=accent, width=3)
    draw.line([(win_x, mid_y), (win_x + win_w, mid_y)], fill=accent, width=3)

    # Мебель — диван/кровать (прямоугольник в нижней части)
    furn_w = rng.randint(300, 500)
    furn_h = rng.randint(80, 140)
    furn_x = rng.randint(50, width - furn_w - 50)
    furn_y = floor_y - furn_h
    furn_color = (
        accent[0] + rng.randint(-20, 20),
        accent[1] + rng.randint(-20, 20),
        accent[2] + rng.randint(-20, 20),
    )
    furn_color = tuple(max(0, min(255, c)) for c in furn_color)
    draw.rounded_rectangle([furn_x, furn_y, furn_x + furn_w, furn_y + furn_h],
                           radius=10, fill=furn_color)
    # Подушки
    for px in range(3):
        px_x = furn_x + 20 + px * (furn_w // 3 - 10)
        px_y = furn_y + 10
        px_s = min(furn_w // 4, furn_h - 25)
        pillow_c = (
            min(255, furn_color[0] + 30),
            min(255, furn_color[1] + 25),
            min(255, furn_color[2] + 20),
        )
        draw.rounded_rectangle([px_x, px_y, px_x + px_s, px_y + px_s],
                               radius=8, fill=pillow_c)

    # Лампа / декор сбоку
    lamp_x = rng.choice([rng.randint(30, 100), rng.randint(width - 130, width - 30)])
    lamp_base_y = floor_y
    lamp_h = rng.randint(180, 280)
    draw.line([(lamp_x, lamp_base_y), (lamp_x, lamp_base_y - lamp_h)], fill=accent, width=4)
    # Абажур
    shade_w = rng.randint(40, 70)
    shade_h = rng.randint(30, 50)
    shade_color = (
        min(255, accent[0] + 60),
        min(255, accent[1] + 50),
        min(255, accent[2] + 40),
    )
    draw.ellipse([lamp_x - shade_w // 2, lamp_base_y - lamp_h - shade_h,
                  lamp_x + shade_w // 2, lamp_base_y - lamp_h + 5],
                 fill=shade_color)

    # Картина на стене
    pic_w = rng.randint(100, 180)
    pic_h = rng.randint(70, 130)
    pic_x = rng.randint(width // 2 + 50, width - pic_w - 50)
    pic_y = rng.randint(int(height * 0.1), int(height * 0.3))
    # Рама
    draw.rectangle([pic_x - 4, pic_y - 4, pic_x + pic_w + 4, pic_y + pic_h + 4], fill=accent)
    # Полотно
    pic_bg = (
        rng.randint(180, 240),
        rng.randint(180, 230),
        rng.randint(170, 220),
    )
    draw.rectangle([pic_x, pic_y, pic_x + pic_w, pic_y + pic_h], fill=pic_bg)

    # Мягкий блюр для реалистичности
    img = img.filter(ImageFilter.GaussianBlur(radius=1.5))

    # Сохраняем в bytes
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


async def download_or_generate_photos(count: int) -> list[bytes]:
    """
    Пытается скачать фото из интернета.
    Если не получается — генерирует через Pillow.
    """
    photos: list[bytes] = []
    
    # Пробуем скачать с picsum.photos (они дают случайные фото по seed)
    print(f"📸 Попытка скачать {count} фото с picsum.photos...")
    downloaded = 0
    
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        for i in range(count):
            seed = f"ecohouse_interior_{i}"
            url = f"https://picsum.photos/seed/{seed}/1200/800"
            try:
                resp = await client.get(url)
                if resp.status_code == 200 and len(resp.content) > 10000:
                    photos.append(resp.content)
                    downloaded += 1
                    if downloaded % 10 == 0:
                        print(f"   ✅ Скачано {downloaded}/{count}")
                else:
                    print(f"   ⚠️  Фото {i}: статус {resp.status_code}, пропускаем")
                    photos.append(_generate_interior_image(i))
            except Exception as e:
                print(f"   ⚠️  Фото {i}: ошибка {e}, генерируем локально")
                photos.append(_generate_interior_image(i))
            
            # Небольшая задержка чтобы не нагружать сервис
            if downloaded > 0 and downloaded % 5 == 0:
                await asyncio.sleep(0.5)
    
    if downloaded == 0:
        print("❌ Не удалось скачать ни одного фото. Генерируем все через Pillow...")
        photos = [_generate_interior_image(i) for i in range(count)]
    
    print(f"📦 Готово: {len(photos)} фото ({downloaded} скачано, {len(photos) - downloaded} сгенерировано)")
    return photos


async def upload_to_storage(file_bytes: bytes, index: int) -> dict:
    """Загружает фото в S3, возвращает {public_url, thumbnail_url}."""
    result = await upload_image(
        file_bytes=file_bytes,
        filename=f"interior_seed_{index}.jpg",
        bucket=BUCKET,
        content_type="image/jpeg",
        generate_thumbnail=True,
    )
    public_url = result["public_url"]
    return {
        "public_url": public_url,
        "thumbnail_url": result.get("variants", {}).get("thumbnail", public_url),
    }


async def main():
    print("=" * 60)
    print("🏠 Миграция изображений интерьеров в S3")
    print("=" * 60)

    # 1. Скачать / сгенерировать фото
    photos = await download_or_generate_photos(NUM_UNIQUE_PHOTOS)

    # 2. Подключиться к S3
    print("\n🔌 Инициализация S3-клиента...")
    await init_client()

    # 3. Загрузить фото
    print(f"\n📤 Загрузка {len(photos)} фото в S3 (папка='{BUCKET}')...")
    uploaded: list[dict] = []
    for i, photo_bytes in enumerate(photos):
        result = await upload_to_storage(photo_bytes, i)
        uploaded.append(result)
        if (i + 1) % 10 == 0:
            print(f"   ✅ Загружено {i + 1}/{len(photos)}")
    print(f"   ✅ Все {len(uploaded)} фото загружены!")

    # 4. Подключиться к PostgreSQL
    print(f"\n🗄️ Подключение к PostgreSQL ({DB_HOST}:{DB_PORT}/{DB_NAME})...")
    pool = await asyncpg.create_pool(
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        host=DB_HOST,
        port=DB_PORT,
        min_size=1,
        max_size=5,
    )

    async with pool.acquire() as conn:
        # 5. Получить все interior_id
        interior_ids = await conn.fetch(
            "SELECT id FROM mydb.interiors WHERE deleted_at IS NULL ORDER BY id"
        )
        print(f"   📋 Найдено {len(interior_ids)} интерьеров")

        if not interior_ids:
            print("❌ Нет интерьеров в БД. Запустите seeds/mock_interiors.sql сначала.")
            await pool.close()
            await close_client()
            return

        # 6. Удалить старые записи
        deleted = await conn.execute("DELETE FROM mydb.interior_images")
        print(f"   🗑️  Удалено старых записей: {deleted}")

        # 7. Вставить новые записи (4 фото на каждый интерьер)
        print(f"\n📝 Вставка новых записей ({PHOTOS_PER_INTERIOR} фото × {len(interior_ids)} интерьеров)...")
        insert_count = 0

        for row in interior_ids:
            iid = row["id"]
            for sort_order in range(1, PHOTOS_PER_INTERIOR + 1):
                # Выбираем фото циклически: каждый интерьер получает разные фото
                photo_idx = (iid * PHOTOS_PER_INTERIOR + sort_order - 1) % len(uploaded)
                photo = uploaded[photo_idx]

                await conn.execute(
                    """
                    INSERT INTO mydb.interior_images
                        (interior_id, image_url, thumbnail_url, sort_order)
                    VALUES ($1, $2, $3, $4)
                    """,
                    iid,
                    photo["public_url"],
                    photo["thumbnail_url"],
                    sort_order,
                )
                insert_count += 1

        print(f"   ✅ Вставлено {insert_count} записей")

        # 8. Проверка
        total = await conn.fetchval("SELECT COUNT(*) FROM mydb.interior_images")
        sample = await conn.fetch(
            "SELECT interior_id, image_url, thumbnail_url FROM mydb.interior_images LIMIT 3"
        )

        print("\n📊 Итоги:")
        print(f"   Всего записей в interior_images: {total}")
        print("   Примеры URL-ов:")
        for s in sample:
            print(f"     interior_id={s['interior_id']}")
            print(f"       image:     {s['image_url']}")
            print(f"       thumbnail: {s['thumbnail_url']}")

    await pool.close()
    await close_client()
    print("\n✅ Миграция завершена!")


if __name__ == "__main__":
    asyncio.run(main())
