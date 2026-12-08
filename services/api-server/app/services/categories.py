import asyncio
import json

import httpx
from fastapi import HTTPException, UploadFile

from app.clients.s3 import upload_image
from app.config import settings
from app.exceptions import CategoryCyclicReference, CategoryNotFound, ImporterUnavailable
from app.models.activity import ActivityAction, ActivityEntity
from app.models.catalog_attributes import (
    CatalogAttributesTree,
    CatalogCategoryNode,
    CatalogSpec,
    CatalogSpecAttribute,
    CatalogSpecCategory,
    CategoryAttributeBinding,
    CategoryAttributeNode,
    DictionaryAttribute,
    kind_of,
)
from app.redis import SafeRedis
from app.repositories.categories import CategoryRepository
from app.services.activity import record_user_activity
from app.services.common import invalidate_all_filter_cache
from app.services.file_release import missing_files
from app.typesense.indexer import category_to_doc
from app.typesense.sync import (
    delete_catalog_item,
    resync_category_products,
    resync_room_category_products,
    upsert_catalog_item,
)
from app.typesense.transliterate import filter_field
from app.utils.logging import get_logger
from app.utils.uploaded_images import check_own_images

logger = get_logger("services.categories")

_CATEGORY_BUCKET = "categories"
# v2: typesense_field указывает на поля фильтров f_*/fn_* (NEC-452), а не на attr_*.
_FILTER_CONFIG_CACHE_PREFIX = "cat_filter_config:v2"
_ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp"}
_MAX_IMAGE_SIZE = 10 * 1024 * 1024  # 10 MB
_RETARGET_TIMEOUT_S = 5.0

# asyncio держит на задачу только слабую ссылку — без множества её соберёт GC.
_background_tasks: set[asyncio.Task] = set()


def _spawn(coro) -> asyncio.Task:
    """Фоновая задача, которую не соберёт сборщик мусора.

    `asyncio.create_task` возвращает объект, на который цикл держит только
    слабую ссылку: брошенная задача может исчезнуть между шагами. Здесь это
    стоит дороже обычного — потерянный `delete_catalog_item` оставляет
    удалённую категорию в коллекции `catalog`, то есть ровно тот дефект,
    ради которого писалась миграция 168 («переиндексация подняла 32
    надгробия обратно на витрину»).
    """
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


async def _retarget_import_mappings(
    source_id: int, target_id: int, *, mapping_ids: list[int] | None = None
) -> list[int] | None:
    """Best-effort: попросить importer перенаправить category-mappings source→target.

    После мержа исходной категории нет (миграция 168). Импортёр держит собственные
    маппинги «категория поставщика → наша категория»; их нужно перенацелить на
    цель мержа, чтобы экран папок показывал живую категорию.

    `mapping_ids` — для отката: двигаются ровно те строки, которые перенацелило
    само объединение, и только пока они всё ещё смотрят на `source_id`. Без
    этого списка обратный вызов «перевести всё с цели на источник» утащил бы за
    собой и папки, которые к объединению отношения не имели.

    Контракт критичен: провал этого вызова (importer недоступен, таймаут, не-2xx)
    НЕ должен ронять мерж — в нашей БД он уже успешно прошёл. Товары папки, которую
    не успели перенацелить, всё равно попадут куда надо: upsert_import_group ведёт
    удалённый id через mydb.live_category_id к живой цели. Логируем и глотаем ошибку.

    Обратный вызов уходит на ОТДЕЛЬНЫЙ адрес (`/retarget-back`), а не на тот же
    с лишним полем. Pydantic молча выбрасывает незнакомые поля, поэтому импортёр
    прошлой сборки принял бы такой запрос и перевёл на источник все папки,
    смотрящие на цель, — включая чужие. На незнакомый адрес он отвечает 404, и
    мы просто ничего не делаем. В окне выката это разница между «папки остались
    на цели» и «папки чужих слияний уехали».

    Возвращает id перенацеленных строк, либо None, если вызов не удался или
    импортёр их не назвал (сборка до этого контракта). None и [] различаются:
    первое — «неизвестно, вернуть будет нечем», второе — «двигать было нечего».
    """
    payload: dict = {"from_category_id": source_id, "to_category_id": target_id}
    path = "retarget"
    if mapping_ids is not None:
        payload["mapping_ids"] = mapping_ids
        path = "retarget-back"
    try:
        async with httpx.AsyncClient(timeout=_RETARGET_TIMEOUT_S) as client:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/category-mappings/{path}",
                headers={"X-Admin-Token": settings.ADMIN_TOKEN},
                json=payload,
            )
            resp.raise_for_status()
            body = resp.json()
            retargeted = body.get("retargeted")
            moved_ids = body.get("mapping_ids")
    except Exception as exc:
        logger.warning(
            "Не удалось перенаправить category-mappings импортёра %s→%s (операция уже "
            "применена, будет догнано позже): %s",
            source_id,
            target_id,
            exc,
        )
        return None

    logger.info(
        "Перенаправлены category-mappings импортёра %s→%s: retargeted=%s",
        source_id,
        target_id,
        retargeted,
    )
    if moved_ids is None:
        # Импортёр старой сборки: перенацелил, но какие строки — не сказал.
        logger.warning(
            "Импортёр не назвал id перенацеленных маппингов %s→%s — откат "
            "объединения не сможет вернуть папки",
            source_id,
            target_id,
        )
        return None
    if mapping_ids is not None and len(moved_ids) != len(mapping_ids):
        # Часть папок с тех пор перенацелили руками — их трогать и не нужно.
        logger.info(
            "Обратный ретаргет %s→%s вернул %s папок из %s: остальные с тех пор "
            "перенацелили вручную",
            source_id, target_id, len(moved_ids), len(mapping_ids),
        )
    return list(moved_ids)


class CategoryService:
    def __init__(self, repo: CategoryRepository, redis: SafeRedis):
        self.repo = repo
        self.redis = redis

    # --- Cache helpers ---

    def _filters_cache_key(self, category_id: int) -> str:
        return f"{settings.FILTERS_CACHE_PREFIX}:{category_id}"

    async def invalidate_filters_cache(self, category_id: int | None = None):
        """Сбросить кэш фильтров. Если category_id=None — сбросить все."""
        if category_id is not None:
            key = self._filters_cache_key(category_id)
            await self.redis.delete(key)
            await self.redis.srem(settings.FILTERS_KEYS_SET, key)
            logger.debug(f"Cache invalidated | key: {key}")
        else:
            await invalidate_all_filter_cache(self.redis)

    async def invalidate_catalog_cache(self):
        await self.redis.delete(
            settings.CATALOG_CACHE_PREFIX,
            settings.CATALOG_MAP_CACHE_PREFIX,
            settings.CATALOG_ROOTS_CACHE_PREFIX,
        )

    # --- Public API ---

    async def get_filterable_attributes(self, category_id: int) -> list[dict]:
        """Получить фильтруемые атрибуты с кэшированием."""
        cat = await self.repo.get_by_id(category_id)
        if not cat:
            raise HTTPException(status_code=404, detail="Категория не найдена")

        cache_key = self._filters_cache_key(category_id)

        # 1. Пробуем взять из кэша
        cached = await self.redis.get(cache_key)
        if cached is not None:
            logger.debug(f"Cache HIT | key: {cache_key}")
            return json.loads(cached)

        # 2. Идём в БД
        logger.debug(f"Cache MISS | key: {cache_key}")
        result = await self.repo.get_filterable_attributes(category_id)

        # 3. Сохраняем в кэш + отслеживаем ключ в Set
        await self.redis.pipeline(
            [
                (
                    "set",
                    cache_key,
                    json.dumps(result, ensure_ascii=False),
                    {"ex": settings.FILTERS_CACHE_TTL},
                ),
                ("sadd", settings.FILTERS_KEYS_SET, cache_key),
            ]
        )

        return result

    async def get_filter_config(self, category_id: int) -> list[dict]:
        """Лёгкий метод: конфиг фильтров для мобилки (без values, с typesense_field).

        Values возвращает Typesense через facet_by — их не нужно тащить из БД.
        Кешируется отдельно от тяжёлого get_filterable_attributes.
        """
        cat = await self.repo.get_by_id(category_id)
        if not cat:
            raise HTTPException(status_code=404, detail="Категория не найдена")

        cache_key = f"{_FILTER_CONFIG_CACHE_PREFIX}:{category_id}"

        cached = await self.redis.get(cache_key)
        if cached is not None:
            logger.debug(f"Cache HIT | key: {cache_key}")
            return json.loads(cached)

        logger.debug(f"Cache MISS | key: {cache_key}")
        result = await self.repo.get_filter_config(category_id)

        for attr in result:
            # «От–до» — по числам (fn_*), всё остальное — галочками по строкам (f_*).
            numeric = attr["value_type"] == "number" and attr["filter_type"] == "range"
            attr["typesense_field"] = filter_field(attr["name"], numeric=numeric)

        await self.redis.pipeline(
            [
                (
                    "set",
                    cache_key,
                    json.dumps(result, ensure_ascii=False),
                    {"ex": settings.FILTERS_CACHE_TTL},
                ),
                ("sadd", settings.FILTERS_KEYS_SET, cache_key),
            ]
        )

        return result

    # --- Делегируем мутации в repo + инвалидируем кэш ---

    async def create_category(self, category, actor: str = "service") -> dict:
        result = await self.repo.create(category, actor)
        await self.invalidate_catalog_cache()
        _spawn(upsert_catalog_item(category_to_doc(result)))
        return result

    async def update_category(self, category_id: int, category):
        result = await self.repo.update(category_id, category, category.model_fields_set)
        await self.invalidate_catalog_cache()
        # parent_id мог измениться → цепочка наследования поменялась
        await self.invalidate_filters_cache()
        if result:
            # name / parent_id / sort_order / is_root могли поменяться → ресинк документа
            _spawn(upsert_catalog_item(category_to_doc(result)))
            if {"name", "parent_id"} & set(category.model_fields_set):
                # Имя, предки и комнаты категории лежат ещё и в документе каждого
                # товара поддерева (category_name, category_ids, room_ids). Без
                # ресинка перевешенная категория не находилась бы фильтром по новому
                # родителю, а по старому — находилась, и в поиске жило бы старое имя.
                _spawn(resync_room_category_products(self.repo.pool, [category_id]))
        return result

    async def reorder_categories(self, items: list) -> None:
        await self.repo.reorder([{"id": i.id, "sort_order": i.sort_order} for i in items])
        await self.invalidate_catalog_cache()
        # sort_order изменился у каждой затронутой категории → ресинк в Typesense
        for item in items:
            cat = await self.repo.get_by_id(item.id)
            if cat:
                _spawn(upsert_catalog_item(category_to_doc(dict(cat))))

    async def delete_category(self, category_id: int, actor: str = "service"):
        await self.repo.delete(category_id, actor)
        await self.invalidate_catalog_cache()
        # Дочерние категории потеряли предка
        await self.invalidate_filters_cache()
        _spawn(delete_catalog_item(f"cat_{category_id}"))

    async def _build_catalog_cache(self) -> tuple[list, dict]:
        """Загружает категории из БД, строит дерево и map, сохраняет все три ключа в Redis.

        Возвращает (roots, categories_map) с int-ключами для прямого использования
        без повторного round-trip к Redis.
        """
        all_categories, product_counts, live_counts = await asyncio.gather(
            self.repo.get_all(),
            self.repo.get_product_counts(),
            self.repo.get_live_product_counts(),
        )
        categories_map = {row["id"]: dict(row) for row in all_categories}

        for cat in categories_map.values():
            cat["subcategories"] = []
            cat["product_count"] = product_counts.get(cat["id"], 0)
            # Второе число: товары, которые держат категорию при удалении.
            # Витринное число их не видит, и экран обещал пустоту там, где
            # сервер отказывал.
            cat["live_product_count"] = live_counts.get(cat["id"], 0)
            if "attributes" not in cat:
                cat["attributes"] = []

        roots = []
        for cat in categories_map.values():
            if cat["parent_id"] is None:
                roots.append(cat)
            else:
                parent = categories_map.get(cat["parent_id"])
                if parent:
                    parent["subcategories"].append(cat)
                else:
                    roots.append(cat)

        roots_only = [{k: v for k, v in cat.items() if k != "subcategories"} for cat in roots]

        await self.redis.pipeline(
            [
                (
                    "set",
                    settings.CATALOG_CACHE_PREFIX,
                    json.dumps(roots, ensure_ascii=False, default=str),
                    {"ex": settings.CATALOG_CACHE_TTL},
                ),
                (
                    "set",
                    settings.CATALOG_MAP_CACHE_PREFIX,
                    json.dumps(categories_map, ensure_ascii=False, default=str),
                    {"ex": settings.CATALOG_CACHE_TTL},
                ),
                (
                    "set",
                    settings.CATALOG_ROOTS_CACHE_PREFIX,
                    json.dumps(roots_only, ensure_ascii=False, default=str),
                    {"ex": settings.CATALOG_CACHE_TTL},
                ),
            ]
        )

        return roots, categories_map

    async def get_category_tree(self, root_only: bool = False) -> list[dict]:
        """Получить дерево категорий (только верифицированные).
        При root_only=True вернуть только корневые рубрики."""
        if root_only:
            cached = await self.redis.get(settings.CATALOG_ROOTS_CACHE_PREFIX)
            if cached is not None:
                logger.debug(f"Cache HIT | key: {settings.CATALOG_ROOTS_CACHE_PREFIX}")
                return json.loads(cached)
        else:
            cached = await self.redis.get(settings.CATALOG_CACHE_PREFIX)
            if cached is not None:
                logger.debug(f"Cache HIT | key: {settings.CATALOG_CACHE_PREFIX}")
                return json.loads(cached)

        logger.debug("Cache MISS | building catalog cache")
        roots, _ = await self._build_catalog_cache()

        if root_only:
            return [{k: v for k, v in cat.items() if k != "subcategories"} for cat in roots]
        return roots

    async def get_category_tree_for_company(
        self, company_id: int, root_only: bool = False
    ) -> list[dict]:
        """Дерево категорий для компании: верифицированные (из кеша) + свои предложенные (из БД)."""
        verified_tree = await self.get_category_tree(root_only=root_only)

        # Добавляем неверифицированные категории этой компании
        unverified = await self.repo.get_unverified_by_company(company_id)
        if not unverified:
            return verified_tree

        # Строим дерево из неверифицированных
        import copy

        tree = copy.deepcopy(verified_tree)

        # Создаём map для быстрого поиска по id
        tree_map: dict[int, dict] = {}

        def _index_tree(nodes: list[dict]):
            for node in nodes:
                tree_map[node["id"]] = node
                if node.get("subcategories"):
                    _index_tree(node["subcategories"])

        _index_tree(tree)

        for row in unverified:
            cat = dict(row)
            cat["subcategories"] = []
            if "attributes" not in cat:
                cat["attributes"] = []
            cat_id = cat["id"]

            if root_only:
                # В режиме root_only вставляем только корневые неверифицированные
                if cat["parent_id"] is None:
                    tree.append({k: v for k, v in cat.items() if k != "subcategories"})
            else:
                tree_map[cat_id] = cat
                if cat["parent_id"] is None:
                    tree.append(cat)
                else:
                    parent = tree_map.get(cat["parent_id"])
                    if parent:
                        if "subcategories" not in parent:
                            parent["subcategories"] = []
                        parent["subcategories"].append(cat)
                    else:
                        tree.append(cat)

        return tree

    async def get_category_by_id(self, category_id: int) -> dict | None:
        cat = await self.repo.get_by_id(category_id)
        if not cat:
            return None
        result = dict(cat)
        children = await self.repo.get_children(category_id)
        result["subcategories"] = [dict(c) for c in children]
        return result

    # --- Category Attributes ---

    async def add_attribute(self, category_id: int, attribute_id: int, sort_order: int = 0):
        await self.repo.add_attribute(category_id, attribute_id, sort_order)
        # Атрибут добавился, фильтры в этой категории теперь могут включать его
        await self.invalidate_filters_cache(category_id)
        # Также нужно сбросить кэш каталога, так как атрибуты возвращаются в get_category* ?
        # В get_by_id (repo) -> get_attributes. Да.
        await self.invalidate_catalog_cache()

    async def remove_attribute(self, category_id: int, attribute_id: int):
        await self.repo.remove_attribute(category_id, attribute_id)
        await self.invalidate_filters_cache(category_id)
        await self.invalidate_catalog_cache()

    async def update_attribute_sorting(self, category_id: int, attribute_id: int, sort_order: int):
        updated = await self.repo.update_attribute_sorting(category_id, attribute_id, sort_order)
        if not updated:
            # Можно выбросить исключение здесь или вернуть False,
            # но сервис обычно управляет логикой.
            # Для простоты выбросим HTTPException, хотя это связывает сервис с HTTP.
            # Лучше вернуть False и обработать в роутере, но другие методы (get_by_id) тоже могут рейзить?
            # В данном проекте сервисы часто возвращают None или dict, а роутер рейзит.
            # Но update методы (update_category) возвращают результат.
            # Давайте вернем False, а роутер обработает.
            return False

        # Сортировка влияет на filters (order by av.sort_order? Нет, там сортировка values)
        # Но attributes тоже сортируются? В repo.get_filterable_attributes сортировка по a.id
        # В repo.get_attributes сортировка не задана явно (но могут)
        # На всякий случай сбросим.
        await self.invalidate_filters_cache(category_id)
        await self.invalidate_catalog_cache()
        return True

    async def set_attributes(self, category_id: int, bindings: list[CategoryAttributeBinding]) -> None:
        """Заменить набор характеристик категории целиком."""
        category = await self.repo.get_by_id(category_id)
        if not category:
            raise CategoryNotFound(f"Категория с id={category_id} не найдена")

        await self.repo.set_attributes(
            category_id,
            [
                {
                    "attribute_id": b.attribute_id,
                    "is_required": b.is_required,
                    "sort_order": b.sort_order,
                }
                for b in bindings
            ],
        )
        # Набор действует и на потомков, поэтому сбрасывается весь кэш фильтров,
        # а не кэш одной категории: у листа под этим узлом состав фильтров тоже
        # только что поменялся.
        await self.invalidate_filters_cache()
        await self.invalidate_catalog_cache()

    # --- Спецификация характеристик ---

    async def get_spec_tree(self) -> CatalogAttributesTree:
        rows = await self.repo.get_spec_tree()
        dictionary = await self.repo.get_dictionary_usage()
        return CatalogAttributesTree(
            categories=[
                CatalogCategoryNode(
                    id=row["id"],
                    name=row["name"],
                    parent_id=row["parent_id"],
                    depth=row["depth"],
                    is_leaf=row["is_leaf"],
                    is_verified=row["is_verified"],
                    product_count=row["product_count"],
                    attributes=[
                        CategoryAttributeNode(
                            attribute_id=a["attribute_id"],
                            name=a["name"],
                            value_type=a["value_type"],
                            kind=kind_of(a["value_type"]),
                            unit=a["unit"],
                            filter_type=a["filter_type"],
                            is_required=a["is_required"],
                            sort_order=a["sort_order"],
                            values_total=a["values_total"],
                            values_canonical=a["values_canonical"],
                            values_pending=a.get("values_pending", 0),
                            filled_count=a["filled_count"],
                        )
                        for a in row["attributes"]
                    ],
                    filled={int(k): v for k, v in (row.get("filled") or {}).items()},
                )
                for row in rows
            ],
            dictionary=[
                DictionaryAttribute(
                    id=d["id"],
                    name=d["name"],
                    value_type=d["value_type"],
                    kind=kind_of(d["value_type"]),
                    unit=d["unit"],
                    product_count=d["product_count"],
                )
                for d in dictionary
            ],
        )

    async def get_catalog_spec(self) -> CatalogSpec:
        """Спецификация листьев для нейронки (NEC-430)."""
        rows = await self.repo.get_spec_for_leaves()
        return CatalogSpec(
            categories=[
                CatalogSpecCategory(
                    id=row["id"],
                    name=row["name"],
                    path=list(row["path"]),
                    attributes=[
                        CatalogSpecAttribute(
                            name=a["name"],
                            kind=kind_of(a["value_type"]),
                            unit=a["unit"],
                            required=a["required"],
                            values=a["values"] or [],
                        )
                        for a in row["attributes"]
                    ],
                )
                for row in rows
            ]
        )

    # --- Image upload ---

    async def _store_image(self, file: UploadFile, filename_stem: str) -> dict:
        """Проверить файл и положить в бакет категорий. В БД ничего не пишет."""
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

        ext = (
            file.filename.rsplit(".", 1)[-1].lower()
            if file.filename and "." in file.filename
            else "png"
        )
        result = await upload_image(
            file_bytes=file_bytes,
            filename=f"{filename_stem}.{ext}",
            bucket=_CATEGORY_BUCKET,
            content_type=content_type,
            generate_thumbnail=True,
        )
        public_url = result["public_url"]
        return {
            "image_url": public_url,
            "thumbnail_url": result["variants"].get("thumbnail", public_url),
        }

    async def _apply_image(self, category_id: int, image_url: str | None, thumbnail_url: str | None) -> None:
        """Записать адреса картинки, сбросить кэш дерева и пересобрать документ каталога.

        Прежнее фото в бакете не трогаем: ключ адресуется содержимым, и тот же
        файл может стоять у другой категории; сирот подбирает
        scripts/cleanup_orphan_s3.py.
        """
        await self.repo.set_image_url(category_id, image_url, thumbnail_url)
        await self.invalidate_catalog_cache()

        updated_cat = await self.repo.get_by_id(category_id)
        if updated_cat:
            _spawn(upsert_catalog_item(category_to_doc(dict(updated_cat))))

    async def upload_image(self, category_id: int, file: UploadFile) -> dict:
        """Загрузить изображение категории и сразу поставить его в карточку."""
        cat = await self.repo.get_by_id(category_id)
        if not cat:
            raise HTTPException(status_code=404, detail="Категория не найдена")

        stored = await self._store_image(file, f"category_{category_id}")
        await self._apply_image(category_id, stored["image_url"], stored["thumbnail_url"])
        return stored

    async def upload_image_file(self, file: UploadFile) -> dict:
        """Загрузить картинку категории, ещё не привязывая её ни к какой категории.

        Админка зовёт это сразу при выборе файла — в том числе в форме новой
        категории, у которой id ещё нет; карточка меняется только привязкой
        (`attach_image`) по «Сохранить». Брошенный файл — обычная сирота бакета.
        """
        return await self._store_image(file, "category")

    async def attach_image(self, category_id: int, image_url: str, thumbnail_url: str) -> dict:
        """Поставить в категорию картинку, загруженную заранее (`upload_image_file`)."""
        cat = await self.repo.get_by_id(category_id)
        if not cat:
            raise HTTPException(status_code=404, detail="Категория не найдена")

        image = {"image_url": image_url, "thumbnail_url": thumbnail_url}
        check_own_images([image], _CATEGORY_BUCKET, url_key="image_url")
        if await missing_files([image_url]):
            raise HTTPException(status_code=422, detail="Фото нужно загрузить заново")

        await self._apply_image(category_id, image_url, thumbnail_url)
        return image

    async def delete_image(self, category_id: int) -> None:
        """Убрать изображение категории. Файл в бакете остаётся — как при замене."""
        cat = await self.repo.get_by_id(category_id)
        if not cat:
            raise HTTPException(status_code=404, detail="Категория не найдена")

        await self._apply_image(category_id, None, None)

    # --- Category Suggestions ---

    async def suggest_categories(self, items: list[dict], company_id: int) -> list[dict]:
        """Предложить категории от лица компании."""
        created = await self.repo.suggest_categories(items, company_id)
        # Синхронизируем в Typesense (fire-and-forget)
        for cat in created:
            doc = category_to_doc(cat)
            doc["suggested_by_company_id"] = company_id
            _spawn(upsert_catalog_item(doc))
        return created

    async def delete_suggestion(self, category_id: int, company_id: int) -> bool:
        """Удалить предложенную категорию компании."""
        deleted = await self.repo.delete_suggestion(category_id, company_id)
        if deleted:
            await self.invalidate_catalog_cache()
            _spawn(delete_catalog_item(f"cat_{category_id}"))
        return deleted

    async def get_suggestions(self) -> list[dict]:
        """Получить все неверифицированные категории (для админа)."""
        return await self.repo.get_unverified()

    async def approve_category(
        self, category_id: int, admin_user_id: int | None, pool, *,
        parent_id: int | None = None, actor: str | None = None,
    ) -> dict | None:
        """Одобрить предложенную категорию, опционально перенося её в другое место каталога.

        `admin_user_id` пуст для сервисного вызова — подтвердила машина, а не пользователь.
        """
        result = await self.repo.approve(category_id, admin_user_id, parent_id=parent_id, actor=actor)
        if not result:
            return None

        await self.invalidate_catalog_cache()

        # Ресинк категории в Typesense
        doc = category_to_doc(result)
        _spawn(upsert_catalog_item(doc))

        # Ресинк товаров в этой категории (category_is_verified изменился)
        _spawn(resync_category_products(pool, category_id))

        # Категории ведут свой аудит (`list_audit`), но он на строковом акторе и
        # только про категории. В журнале это же действие стоит рядом с
        # остальными действиями того же админа — ради этого он и нужен.
        await record_user_activity(
            pool,
            actor_user_id=admin_user_id,
            action=ActivityAction.APPROVED,
            entity_type=ActivityEntity.CATEGORY,
            entity_id=category_id,
            metadata={"parent_id": parent_id} if parent_id is not None else None,
        )

        return result

    async def reject_category(
        self, category_id: int, redirect_to_category_id: int, pool, actor: str = "service"
    ) -> list[int]:
        """Отклонить предложение с перенаправлением товаров (обратимо через merge_category).

        `require_unverified_source` обязателен: с переходом на обратимое
        объединение эта ручка потеряла проверку, которая была у прежнего
        `reject_with_redirect`, и «отклонить предложение» стало способом снести
        любой проверенный раздел каталога.

        Возвращает id товарных ГРУПП (карточек), а не отдельных товаров.
        """
        result = await self.merge_category(
            source_id=category_id, target_id=redirect_to_category_id, actor=actor, pool=pool,
            require_unverified_source=True,
        )
        return result["product_group_ids"]

    async def merge_category(
        self, source_id: int, target_id: int, actor: str, pool, *,
        require_unverified_source: bool = False,
    ) -> dict:
        """Объединить категорию (обратимо). Делегирует в repo, чистит кэш, ресинкает Typesense."""
        result = await self.repo.merge_category(
            source_id=source_id, target_id=target_id, actor=actor,
            require_unverified_source=require_unverified_source,
        )
        await self.invalidate_catalog_cache()
        # Источника в дереве больше нет: у его потомков наследование оборвалось
        # бы, а сам он держит ключ фильтров до конца TTL. Ровно то же делает
        # delete_category — объединение тоже удаление.
        await self.invalidate_filters_cache()
        room_ids = result.get("room_ids") or []
        if room_ids:
            # Состав комнаты кэшируется: без сброса приложение ещё TTL показывало
            # бы удалённый источник вместо категории, в которую переехали товары.
            await self.redis.delete(
                settings.ROOMS_CACHE_PREFIX,
                *(f"{settings.ROOM_CACHE_PREFIX}:{room_id}" for room_id in room_ids),
            )
        _spawn(delete_catalog_item(f"cat_{source_id}"))
        _spawn(resync_category_products(pool, target_id))
        # Привязка комнаты действует на всё поддерево, а ресинк выше берёт
        # только товары самой цели (`pg.category_id = $1`). Если цель — раздел с
        # подкатегориями, её потомки остались бы со старыми room_ids и в комнату
        # не попали до полной переиндексации.
        copied_room_ids = result.get("copied_room_ids") or []
        if copied_room_ids:
            _spawn(resync_room_category_products(pool, [target_id]))
        # Best-effort: перенацелить маппинги импортёра source→target. Провал не
        # роняет мерж (см. _retarget_import_mappings). Список перенацеленных
        # строк ложится в запись объединения — им откат вернёт папки назад.
        mapping_ids = await _retarget_import_mappings(source_id, target_id)
        if mapping_ids is not None and result.get("merge_id") is not None:
            try:
                await self.repo.save_import_mapping_ids(result["merge_id"], mapping_ids)
            except Exception as exc:
                logger.warning(
                    "Не удалось записать id перенацеленных маппингов для merge_id=%s: %s",
                    result["merge_id"], exc,
                )
        await record_user_activity(
            pool,
            action=ActivityAction.MERGED,
            entity_type=ActivityEntity.CATEGORY,
            entity_id=source_id,
            metadata={
                "target_id": target_id,
                "merge_id": result.get("merge_id"),
                "product_groups": len(result.get("product_group_ids") or []),
            },
        )
        return result

    async def revert_merge(
        self, merge_id: int, actor: str, pool, *, retarget_id: int | None = None
    ) -> dict:
        """Откатить объединение: источник воссоздаётся из снимка, товары возвращаются.

        С retarget_id товары уходят в третью категорию, источник всё равно
        воссоздаётся. Документ каталога нужен источнику в любом случае — объединение
        его удалило; кэш комнат сбрасывается, раз им вернулись привязки.
        """
        result = await self.repo.revert_merge(merge_id, actor, retarget_id=retarget_id)
        await self.invalidate_catalog_cache()
        await self.invalidate_filters_cache()
        room_ids = result.get("room_ids") or []
        if room_ids:
            await self.redis.delete(
                settings.ROOMS_CACHE_PREFIX,
                *(f"{settings.ROOM_CACHE_PREFIX}:{room_id}" for room_id in room_ids),
            )
        src = await self.repo.get_by_id(result["source_id"])
        if src:
            _spawn(upsert_catalog_item(category_to_doc(dict(src))))
        # Поддерево ресинкать не нужно: объединение не берёт категорию с
        # подкатегориями, а завести их у удалённого id нельзя (FK на parent_id),
        # так что воскресший источник всегда лист.
        _spawn(resync_category_products(pool, result["restored_to"]))
        outcome = await self._restore_import_mappings(merge_id, result)
        result["import_mappings"] = outcome
        # Пессимистичный исход уже стоит — его записала транзакция отката. Здесь
        # остаётся только снять тревогу по факту успеха, и провал этой записи
        # безопасен: строка останется `failed`, а повтор с экрана идемпотентен и
        # закроет её, ничего не двигая.
        if outcome == "restored":
            try:
                await self.repo.set_import_mappings_status(merge_id, "restored")
            except Exception as exc:
                logger.warning(
                    "Папки для merge_id=%s вернулись, но отметить это не вышло: %s",
                    merge_id, exc,
                )
        await record_user_activity(
            pool,
            action=ActivityAction.RESTORED,
            entity_type=ActivityEntity.CATEGORY,
            entity_id=result["restored_to"],
            metadata={"merge_id": merge_id, "retarget_id": retarget_id},
        )
        return result

    async def _restore_import_mappings(self, merge_id: int, result: dict) -> str:
        """Вернуть папки импортёра туда же, куда откат вернул группы.

        Объединение переводит маппинги «папка поставщика → категория» на цель и
        заодно сбрасывает хэши фидов, чтобы товары пере-разложились. Пока откат
        этого не делал, он отменялся сам собой: первый же изменившийся фид
        укладывал группы с `category_source='import'` обратно в цель — через
        сутки после того, как админ увидел «объединение откачено».

        Двигаются ровно те строки, которые перенацелило это объединение
        (`import_mapping_ids`), и только пока они всё ещё смотрят на текущую
        живую цель: тем же правилом откат двигает и товарные группы. Папку,
        перенацеленную человеком после объединения, откат не трогает.

        Объединения старше миграции 177 (и те, где импортёр в тот момент не
        ответил) списка не имеют: вернуть их папки нечем, и это говорится в лог,
        а не молчаливо пропускается — иначе расхождение всплывёт импортом.

        Вызов идёт по HTTP уже после коммита отката, поэтому он умеет не
        удаться сам по себе: импортёр лежит, таймаут, 404 на незнакомом адресе.
        Откат при этом состоялся, а папки остались на цели — то же тихое
        возвращение товаров, только в узком окне. Поэтому исход не глотается:
        `failed` уезжает на экран, остаётся в записи объединения
        (`import_mappings_status`, поставленный транзакцией отката) и пишется
        ERROR-ом со списком папок, по которому это чинится руками или кнопкой.

        Возвращает `restored` | `failed` | `unknown` | `none`.
        """
        if not result.get("has_import_mapping_ids"):
            logger.warning(
                "Откат объединения source_id=%s: id перенацеленных маппингов неизвестны — "
                "папки импортёра остались на цели, перенацельте их вручную",
                result.get("source_id"),
            )
            return "unknown"
        mapping_ids = result.get("import_mapping_ids") or []
        if not mapping_ids:
            return "none"
        moved_from = result.get("moved_from")
        if moved_from is None:
            logger.warning(
                "Откат объединения source_id=%s: живой цели у объединения нет, "
                "папки импортёра трогать не по чему",
                result.get("source_id"),
            )
            return "unknown"
        returned = await _retarget_import_mappings(
            moved_from, result["restored_to"], mapping_ids=mapping_ids
        )
        if returned is None:
            logger.error(
                "Откат объединения merge_id=%s: папки импортёра %s остались на категории %s "
                "вместо %s — импортёр не ответил. Товары этих папок вернёт в цель ближайший "
                "импорт, перенацельте их вручную или повторите возврат с экрана",
                merge_id, mapping_ids, moved_from, result["restored_to"],
            )
            return "failed"
        return "restored"

    async def retry_import_mappings(self, merge_id: int) -> str:
        """Повторить неудавшийся возврат папок импортёра — или закрыть вопрос.

        Без этого предупреждение на экране нечем снять: отметку ставил только
        удачный автоматический возврат, а он уже не повторится. Строка висела бы
        вечно и заслоняла следующую настоящую.

        `failed` — повторяем вызов. Он идемпотентен и самоочищается: если админ
        перенацелил папки руками, они больше не смотрят на прежнюю цель, вызов
        не двигает ничего и возвращает пустой список — вопрос всё равно закрыт.
        `unknown` — двигать нечем, остаётся отметить, что разобрались.

        Возвращает новый исход: `restored` или `resolved`.
        """
        state = await self.repo.get_import_mappings_state(merge_id)
        if state is None:
            raise CategoryNotFound(f"Объединение id={merge_id} не найдено")
        if state["status"] != "reverted":
            raise CategoryCyclicReference(
                f"Объединение id={merge_id} не откачено — возвращать папки не с чего"
            )
        if state["import_mappings_status"] not in ("failed", "unknown"):
            raise CategoryCyclicReference(
                f"У объединения id={merge_id} нет незакрытых папок импортёра "
                f"(исход: {state['import_mappings_status'] or 'неизвестен'})"
            )

        mapping_ids = list(state["import_mapping_ids"] or [])
        destination = state["import_mappings_target_id"]
        moved_from = state["moved_from"]
        if mapping_ids and destination is not None and moved_from is not None:
            returned = await _retarget_import_mappings(
                moved_from, destination, mapping_ids=mapping_ids
            )
            if returned is None:
                raise ImporterUnavailable(
                    "Импортёр не ответил. Папки остались на прежней категории, "
                    "попробуйте ещё раз позже."
                )
            await self.repo.set_import_mappings_status(merge_id, "restored")
            return "restored"

        # Возвращать нечем: списка папок нет либо живой цели больше нет.
        # Человек разбирается руками, а отметка снимает предупреждение.
        await self.repo.set_import_mappings_status(merge_id, "resolved")
        return "resolved"

    async def list_merges(
        self, status: str | None = "active", *, pending_import_mappings: bool = False,
    ) -> list[dict]:
        return await self.repo.list_merges(
            status=status, pending_import_mappings=pending_import_mappings
        )

    async def list_audit(
        self, *, actor: str | None = None, category_id: int | None = None, limit: int = 100
    ) -> list[dict]:
        return await self.repo.list_audit(actor=actor, category_id=category_id, limit=limit)

    async def reject_and_create_category(
        self,
        category_id: int,
        name: str,
        parent_id: int | None,
        sort_order: int,
        admin_user_id: int,
        pool,
    ) -> dict:
        """Отклонить категорию, создать новую верифицированную и перенаправить товары.

        Порядок операций принадлежит репозиторию и делается одной транзакцией:
        имя отклонённого предложения обязано освободиться до вставки новой
        категории. Раньше здесь шли три отдельные транзакции подряд (create,
        approve, reject_with_redirect), вставка была первой, и переиспользовать
        имя предложения было невозможно.
        """
        result = await self.repo.reject_and_create(
            rejected_id=category_id,
            name=name,
            parent_id=parent_id,
            sort_order=sort_order,
            admin_user_id=admin_user_id,
            actor=f"admin:{admin_user_id}",
        )
        new_cat = result["new_category"]

        await self.invalidate_catalog_cache()

        # Typesense sync
        _spawn(upsert_catalog_item(category_to_doc(new_cat)))
        _spawn(delete_catalog_item(f"cat_{category_id}"))
        _spawn(resync_category_products(pool, new_cat["id"]))

        await record_user_activity(
            pool,
            actor_user_id=admin_user_id,
            action=ActivityAction.REJECTED,
            entity_type=ActivityEntity.CATEGORY,
            entity_id=category_id,
            metadata={
                "new_category_id": new_cat["id"],
                "new_name": name,
                "products_moved": len(result["product_ids"]),
            },
        )
        return {
            "status": "success",
            "new_category": new_cat,
            "products_moved": len(result["product_ids"]),
        }
