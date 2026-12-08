import asyncio
import json

from fastapi import HTTPException, UploadFile

from app.clients.s3 import upload_image
from app.config import settings
from app.exceptions import NotFoundError, ValidationError
from app.models import RoomCategoryReorderItem, RoomCreate, RoomReorderItem, RoomUpdate
from app.redis import SafeRedis
from app.repositories.categories import CategoryRepository
from app.repositories.rooms import RoomRepository
from app.services.file_release import missing_files
from app.typesense.indexer import room_to_doc
from app.typesense.sync import resync_room_category_products, upsert_catalog_item
from app.utils.logging import get_logger
from app.utils.uploaded_images import check_own_images

logger = get_logger("services.rooms")

_ROOM_BUCKET = "rooms"
_ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp"}
_MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB

# asyncio держит на задачу только слабую ссылку — без множества её соберёт GC.
_background_tasks: set[asyncio.Task] = set()


def _spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task

class RoomService:
    def __init__(
        self,
        room_repo: RoomRepository,
        category_repo: CategoryRepository,
        redis: SafeRedis,
    ):
        self.room_repo = room_repo
        self.category_repo = category_repo
        self.redis = redis

    @staticmethod
    def _cache_key(room_id: int) -> str:
        return f"{settings.ROOM_CACHE_PREFIX}:{room_id}"

    async def invalidate_cache(self, *room_ids: int) -> None:
        keys = [settings.ROOMS_CACHE_PREFIX]
        keys.extend(self._cache_key(room_id) for room_id in dict.fromkeys(room_ids))
        await self.redis.delete(*keys)

    async def create(self, room: RoomCreate) -> dict:
        created = await self.room_repo.create(room)
        await self.invalidate_cache(created["id"])
        return created

    async def get_all(self) -> list[dict]:
        cached = await self.redis.get(settings.ROOMS_CACHE_PREFIX)
        if cached is not None:
            logger.debug(f"Cache HIT | key: {settings.ROOMS_CACHE_PREFIX}")
            return json.loads(cached)

        logger.debug(f"Cache MISS | key: {settings.ROOMS_CACHE_PREFIX}")
        rooms = await self.room_repo.get_all_with_categories()
        await self.redis.set(
            settings.ROOMS_CACHE_PREFIX,
            json.dumps(rooms, ensure_ascii=False, default=str),
            ex=settings.ROOMS_CACHE_TTL,
        )
        return rooms

    async def get_by_id(self, room_id: int) -> dict:
        cache_key = self._cache_key(room_id)
        cached = await self.redis.get(cache_key)
        if cached is not None:
            logger.debug(f"Cache HIT | key: {cache_key}")
            return json.loads(cached)

        logger.debug(f"Cache MISS | key: {cache_key}")
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        await self.redis.set(
            cache_key,
            json.dumps(room, ensure_ascii=False, default=str),
            ex=settings.ROOMS_CACHE_TTL,
        )
        return room

    async def update(self, room_id: int, room: RoomUpdate) -> dict:
        updated = await self.room_repo.update(room_id, room)
        if not updated:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        await self.invalidate_cache(room_id)
        return updated

    async def delete(self, room_id: int):
        deleted = await self.room_repo.delete(room_id)
        if not deleted:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        await self.invalidate_cache(room_id)

    async def reorder(self, items: list[RoomReorderItem]) -> None:
        await self.room_repo.reorder([{"id": i.id, "sort_order": i.sort_order} for i in items])
        await self.invalidate_cache(*(item.id for item in items))

    async def add_category(self, room_id: int, category_id: int):
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")

        category = await self.category_repo.get_by_id(category_id)
        if not category:
            raise NotFoundError(f"Категория с id={category_id} не найдена")

        blocked = await self.room_repo.find_blocked_by_ancestor(room_id, [category_id])
        if blocked:
            raise ValidationError(
                f"Нельзя добавить категорию: в комнате уже есть её родительская категория «{blocked[0]['ancestor_name']}»"
            )

        await self.room_repo.add_category(room_id, category_id)
        await self.invalidate_cache(room_id)
        asyncio.create_task(
            resync_room_category_products(self.room_repo.pool, [category_id])
        )

    async def add_categories_batch(self, room_id: int, category_ids: list[int]) -> None:
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")

        blocked = await self.room_repo.find_blocked_by_ancestor(room_id, category_ids)
        if blocked:
            details = ", ".join(
                f"id={r['category_id']} (родитель: «{r['ancestor_name']}»)" for r in blocked
            )
            raise ValidationError(
                f"Нельзя добавить категории — в комнате уже есть их родительские категории: {details}"
            )

        await self.room_repo.add_categories_batch(room_id, category_ids)
        await self.invalidate_cache(room_id)
        asyncio.create_task(
            resync_room_category_products(self.room_repo.pool, category_ids)
        )

    async def remove_category(self, room_id: int, category_id: int):
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        await self.room_repo.remove_category(room_id, category_id)
        await self.invalidate_cache(room_id)
        asyncio.create_task(
            resync_room_category_products(self.room_repo.pool, [category_id])
        )

    async def remove_categories_batch(self, room_id: int, category_ids: list[int]) -> None:
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        await self.room_repo.remove_categories_batch(room_id, category_ids)
        await self.invalidate_cache(room_id)
        asyncio.create_task(
            resync_room_category_products(self.room_repo.pool, category_ids)
        )

    async def set_categories(self, room_id: int, category_ids: list[int]) -> None:
        """Атомарно заменить категории комнаты. Пустой список — очистить все."""
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")

        if category_ids:
            blocked = await self._find_ancestor_conflicts(category_ids)
            if blocked:
                details = ", ".join(
                    f"id={r['category_id']} (родитель: «{r['ancestor_name']}»)"
                    for r in blocked
                )
                raise ValidationError(
                    f"В переданном списке есть дочерние категории при наличии родительских: {details}"
                )

        old_category_ids = await self.room_repo.get_room_category_ids(room_id)
        await self.room_repo.set_categories(room_id, category_ids)
        await self.invalidate_cache(room_id)

        affected = list(set(old_category_ids) | set(category_ids))
        if affected:
            asyncio.create_task(
                resync_room_category_products(self.room_repo.pool, affected)
            )

    async def _find_ancestor_conflicts(self, category_ids: list[int]) -> list[dict]:
        """Найти категории из списка, у которых есть предок тоже в этом же списке."""
        if len(category_ids) < 2:
            return []
        query = """
            WITH RECURSIVE ancestors AS (
                SELECT id AS orig_id, id, parent_id
                FROM mydb.categories
                WHERE id = ANY($1::int[])

                UNION ALL

                SELECT a.orig_id, c.id, c.parent_id
                FROM mydb.categories c
                JOIN ancestors a ON c.id = a.parent_id
            )
            SELECT DISTINCT a.orig_id AS category_id, cat.name AS ancestor_name
            FROM ancestors a
            JOIN mydb.categories cat ON cat.id = a.id
            WHERE a.id != a.orig_id
              AND a.id = ANY($1::int[])
        """
        rows = await self.room_repo.pool.fetch(query, category_ids)
        return [dict(r) for r in rows]

    async def reorder_categories(
        self, room_id: int, items: list[RoomCategoryReorderItem]
    ) -> None:
        """Задать приоритет выдачи категорий внутри комнаты."""
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")

        linked_ids = set(await self.room_repo.get_room_category_ids(room_id))
        unknown = [i.category_id for i in items if i.category_id not in linked_ids]
        if unknown:
            raise ValidationError(
                "Категории не привязаны к комнате: "
                + ", ".join(f"id={cid}" for cid in unknown)
            )

        await self.room_repo.reorder_categories(
            room_id,
            [{"category_id": i.category_id, "sort_order": i.sort_order} for i in items],
        )
        await self.invalidate_cache(room_id)
        # sort_order категории входит в room_rank_<room_id> товаров её поддерева —
        # без ресинка новый приоритет виден в списке категорий, но не в выдаче.
        asyncio.create_task(
            resync_room_category_products(
                self.room_repo.pool, [i.category_id for i in items]
            )
        )

    async def get_category_ids(self, room_id: int) -> list[int]:
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise NotFoundError(f"Комната с id={room_id} не найдена")
        return await self.room_repo.get_room_category_ids(room_id)

    # --- Image upload ---

    async def _store_image(self, file: UploadFile, filename_stem: str) -> dict:
        """Проверить файл и положить в бакет комнат. В БД ничего не пишет."""
        content_type = file.content_type or ""
        if content_type not in _ALLOWED_IMAGE_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Недопустимый тип файла. Допустимые форматы: PNG, JPEG, GIF, WEBP",
            )

        file_bytes = await file.read()
        if not file_bytes:
            raise HTTPException(status_code=400, detail="Файл пуст")
        if len(file_bytes) > _MAX_IMAGE_SIZE:
            raise HTTPException(status_code=400, detail="Размер файла превышает 10 МБ")

        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "png"
        result = await upload_image(
            file_bytes=file_bytes,
            filename=f"{filename_stem}.{ext}",
            bucket=_ROOM_BUCKET,
            content_type=content_type,
            generate_thumbnail=True,
        )
        public_url = result["public_url"]
        return {
            "image_url": public_url,
            "thumbnail_url": result["variants"].get("thumbnail", public_url),
        }

    async def _apply_image(self, room_id: int, image_url: str | None, thumbnail_url: str | None) -> None:
        """Записать адреса снимка, сбросить кэш комнат и пересобрать документ каталога.

        Прежнее фото в бакете не трогаем: ключ адресуется содержимым, и тот же
        файл может стоять у другой комнаты; сирот подбирает
        scripts/cleanup_orphan_s3.py.
        """
        await self.room_repo.set_image_url(room_id, image_url, thumbnail_url)
        await self.invalidate_cache(room_id)

        updated_room = await self.room_repo.get_by_id(room_id)
        if updated_room:
            _spawn(upsert_catalog_item(room_to_doc(dict(updated_room))))

    async def upload_image(self, room_id: int, file: UploadFile) -> dict:
        """Загрузить изображение комнаты и сразу поставить его в карточку."""
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise HTTPException(status_code=404, detail="Комната не найдена")

        stored = await self._store_image(file, f"room_{room_id}")
        await self._apply_image(room_id, stored["image_url"], stored["thumbnail_url"])
        return stored

    async def upload_image_file(self, file: UploadFile) -> dict:
        """Загрузить снимок комнаты, ещё не привязывая его ни к какой комнате.

        Админка зовёт это сразу при выборе файла — в том числе в форме новой
        комнаты, у которой id ещё нет; карточка меняется только привязкой
        (`attach_image`) по «Сохранить». Брошенный файл — обычная сирота бакета.
        """
        return await self._store_image(file, "room")

    async def attach_image(self, room_id: int, image_url: str, thumbnail_url: str) -> dict:
        """Поставить в комнату снимок, загруженный заранее (`upload_image_file`)."""
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise HTTPException(status_code=404, detail="Комната не найдена")

        image = {"image_url": image_url, "thumbnail_url": thumbnail_url}
        check_own_images([image], _ROOM_BUCKET, url_key="image_url")
        if await missing_files([image_url]):
            raise HTTPException(status_code=422, detail="Фото нужно загрузить заново")

        await self._apply_image(room_id, image_url, thumbnail_url)
        return image

    async def delete_image(self, room_id: int) -> None:
        """Убрать изображение комнаты. Файл в бакете остаётся — как при замене."""
        room = await self.room_repo.get_by_id(room_id)
        if not room:
            raise HTTPException(status_code=404, detail="Комната не найдена")

        await self._apply_image(room_id, None, None)
