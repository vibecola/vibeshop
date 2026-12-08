import asyncio
import time

from fastapi import HTTPException, UploadFile

import app.typesense.sync as ts_sync
from app.clients.s3 import upload_image_stream as mediabucket_upload_stream
from app.exceptions import ProductExists, ProductGroupNotFound, ProductNotFound
from app.models import UserType
from app.models.activity import ActivityAction, ActivityEntity
from app.models.product_groups import ProductGroupCreate
from app.models.products import (
    MAX_PRODUCT_IMAGES,
    ProductCreate,
    ProductListItem,
    ProductListParams,
    ProductListResponse,
    ProductUpdate,
)
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.repositories.product_groups import ProductGroupRepository
from app.repositories.products import ProductRepository
from app.repositories.rooms import RoomRepository
from app.services.activity import record_user_activity
from app.services.feed.product_quality import recompute_product_quality
from app.services.file_release import missing_files, schedule_release
from app.services.filter_layer.recompute import schedule_products
from app.services.product_publication import evaluate_product_publish_readiness
from app.services.products_card import build_product_card
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger
from app.utils.uploaded_images import check_own_images

logger = get_logger("services.products")

_PRODUCT_IMAGE_BUCKET = "products"
_PRODUCT_IMAGE_LIMIT = MAX_PRODUCT_IMAGES
_PRODUCT_IMAGE_MAX_SIZE = 20 * 1024 * 1024
_PRODUCT_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
_IMAGE_LIMIT_DETAIL = f"Нельзя загрузить более {MAX_PRODUCT_IMAGES} фотографий для одного товара"


class ProductService:
    def __init__(
        self,
        product_repo: ProductRepository,
        product_group_repo: ProductGroupRepository,
        company_repo: CompanyRepository,
        category_repo: CategoryRepository,
        room_repo: RoomRepository,
    ):
        self.product_repo = product_repo
        self.product_group_repo = product_group_repo
        self.company_repo = company_repo
        self.category_repo = category_repo
        self.room_repo = room_repo

    async def _verify_product_group_ownership(self, product_group_id: int, user_id: int):
        product_group = await self.product_group_repo.get_by_id(product_group_id)
        if not product_group:
            raise ProductGroupNotFound("Группа товаров не найдена")
        
        company = await self.company_repo.get_by_id(product_group['company_id'], is_admin=True)
        if not company or company['user_id'] != user_id:
             raise HTTPException(status_code=403, detail="Вы не владеете этой группой товаров")
        return product_group

    async def _verify_product_ownership(self, product_id: int, user_id: int):
        owner_user_id = await self.product_repo.get_owner_user_id(product_id)
        if owner_user_id is None:
            raise ProductNotFound("Товар не найден")
        if owner_user_id != user_id:
            raise HTTPException(status_code=403, detail="Вы не владеете этим товаром")

    def _schedule_product_sync(self, product_id: int) -> None:
        """Индекс Typesense и заполненность для ленты — одной точкой.

        Раньше шесть мест звали asyncio.create_task(fetch_and_upsert_product)
        напрямую: новый путь записи обновлял бы документ и забывал балл ленты.
        Заодно здесь ts_sync.schedule, а не голый create_task: asyncio держит
        только слабую ссылку на задачу, и сборщик мусора мог её забрать.
        """
        ts_sync.schedule(ts_sync.fetch_and_upsert_product(self.product_repo.pool, product_id))
        ts_sync.schedule(recompute_product_quality(self.product_repo.pool, product_id))
        schedule_products(self.product_repo.pool, [product_id])

    async def _validate_can_publish(self, product_id: int):
        """Проверяет, что товар можно опубликовать.

        Raises HTTPException 422 если:
        - нет ни одного фото
        - не заполнены атрибуты, являющиеся осями вариации группы
        """
        readiness = await self.product_repo.get_publish_readiness(product_id)
        decision = evaluate_product_publish_readiness(
            readiness,
            publish_after_upload=True,
            require_variation_axes=True,
        )

        errors = []
        if "missing_price" in decision.reasons:
            errors.append("Для публикации товара необходимо указать цену")
        if "missing_images" in decision.reasons:
            errors.append("Для публикации товара необходимо добавить хотя бы одно фото")
        if "missing_variation_axis_attrs" in decision.reasons:
            # Фильтруем None значения как дополнительная защита (должны быть отфильтрованы в репозитории)
            attrs = decision.missing_axis_attrs
            if attrs:
                attrs_str = ", ".join(attrs)
                errors.append(
                    "Для публикации необходимо заполнить характеристики, "
                    f"по которым покупатели выбирают вариант товара: {attrs_str}"
                )

        if errors:
            raise HTTPException(
                status_code=422,
                detail="\n".join(errors),
            )

    # --- Products (formerly Items/Variants) ---

    async def create_product_as_admin(
        self,
        product: ProductCreate,
        company_id: int | None,
        current_user: dict,
    ) -> dict:
        if current_user["user_type"] != UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if product.product_group_id is None:
            if company_id is None:
                raise HTTPException(
                    status_code=400,
                    detail="Необходимо указать company_id при создании товара без product_group_id",
                )
            if product.category_id is None:
                raise HTTPException(
                    status_code=400,
                    detail="Необходимо указать category_id или product_group_id",
                )

            company = await self.company_repo.get_by_id(company_id, is_admin=True)
            if not company:
                raise HTTPException(
                    status_code=404,
                    detail=f"Компания с id={company_id} не найдена",
                )

            category = await self.category_repo.get_by_id(product.category_id)
            if not category:
                raise HTTPException(
                    status_code=404,
                    detail=f"Категория с id={product.category_id} не найдена",
                )

            group_data = ProductGroupCreate(category_id=product.category_id, company_id=company_id)
            new_group = await self.product_group_repo.create_product_group(group_data)
            product.product_group_id = new_group["id"]

        return await self.create_product(product, current_user)

    async def create_product(self, product: ProductCreate, current_user: dict) -> dict:
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        warnings: list[str] = []
        auto_created_group = False

        if product.product_group_id is None:
            if product.category_id is None:
                raise HTTPException(status_code=400, detail="Необходимо указать category_id или product_group_id")

            try:
                company = await self.company_repo.get_by_user_id(current_user['id'])
                company_id = company['id']
            except Exception:
                raise HTTPException(status_code=400, detail="Компания не найдена для данного пользователя")

            category = await self.category_repo.get_by_id(product.category_id)
            if not category:
                raise HTTPException(status_code=404, detail=f"Категория с id={product.category_id} не найдена")

            group_data = ProductGroupCreate(category_id=product.category_id, company_id=company_id)
            new_group = await self.product_group_repo.create_product_group(group_data)
            product.product_group_id = new_group['id']
            auto_created_group = True
        elif current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_group_ownership(product.product_group_id, current_user['id'])

        if product.old_price:
            if product.old_price > product.price:
                product.discount_percent = int(round(((product.old_price - product.price) / product.old_price) * 100))
            else:
                product.old_price = None
                product.discount_percent = None
        else:
            product.discount_percent = None

        product.is_published = False  # товары всегда создаются как черновики
        variation_axis_attributes = product.variation_axis_attributes

        try:
            product_id = await self.product_repo.create(product)
        except ProductExists as e:
            raise HTTPException(status_code=409, detail=str(e))

        # Устанавливаем оси вариаций только при автосоздании группы
        if variation_axis_attributes and auto_created_group:
            attr_id_map = await self.product_repo.get_or_create_attribute_ids_by_names(variation_axis_attributes)
            attr_ids = [attr_id_map[name] for name in variation_axis_attributes if name in attr_id_map]
            if attr_ids:
                await self.product_group_repo.set_variation_attributes(product.product_group_id, attr_ids)

        self._schedule_product_sync(product_id)
        result = await self.get_product_by_id(product_id, active_variants_only=False)
        if warnings:
            result["warnings"] = warnings
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            company_id=result.get("company_id"),
            metadata={"auto_created_group": auto_created_group},
        )
        return result

    async def get_by_product_group(self, product_group_id: int) -> list[dict]:
        products = await self.product_repo.get_by_product_group(product_group_id)
        result = []
        for p in products:
            d = dict(p)
            d["product_group_id"] = d.pop("group_id")
            result.append(d)
        return result

    async def list_products(self, params: ProductListParams) -> ProductListResponse:
        """Каталог товаров с фильтрацией по городу, категориям, комнате, скидкам и атрибутам."""
        # Определяем category_ids: из category_id ИЛИ room_id (взаимоисключающие)
        category_ids = None
        if params.category_id is not None:
            category_ids = await self._resolve_category_ids(params.category_id)
        elif params.room_id is not None:
            category_ids = await self._resolve_room_category_ids(params.room_id)

        # Оборачиваем search в %...% для ILIKE
        search = f"%{params.search}%" if params.search else None

        offset = (params.page - 1) * params.page_size
        rows, total = await self.product_repo.list_products(
            city_id=params.city_id,
            category_ids=category_ids,
            discount_only=params.discount_only,
            attributes=params.attributes,
            price_min=params.price_min,
            price_max=params.price_max,
            search=search,
            limit=params.page_size,
            offset=offset,
        )

        pages = max(1, (total + params.page_size - 1) // params.page_size)
        items = [
            ProductListItem(
                id=r['id'],
                name=r['name'],
                sku=r['sku'],
                price=r['price'],
                discount_percent=r['discount_percent'],
                old_price=r['old_price'],
                unit=r['unit'],
                quantity=r['quantity'],
                product_group_id=r['group_id'],  # DB column group_id = product_group_id
                is_published=r['is_published'],
                created_at=r['created_at'],
            )
            for r in rows
        ]
        return ProductListResponse(
            items=items, total=total,
            page=params.page, page_size=params.page_size, pages=pages,
        )

    async def _resolve_category_ids(self, category_id: int) -> list[int]:
        """Рекурсивный CTE — получить id категории + все подкатегории на любую глубину."""
        return await self.category_repo.get_subtree_ids(category_id)

    async def _resolve_room_category_ids(self, room_id: int) -> list[int]:
        """Получить все category_id, связанные с комнатой через room_categories."""
        return await self.room_repo.get_room_category_ids(room_id)
    
    async def get_product_by_id(
        self, product_id: int, active_variants_only: bool = True, public_only: bool = False
    ) -> dict:
        product = await self.product_repo.get_by_id(product_id)
        if not product:
            raise ProductNotFound("Товар не найден")
        # Категория — часть публичности, как в `visibility.product_is_public`:
        # товар несопоставленной папки опубликован поставщиком и лежит в БД, но
        # на витрине его нет, и по прямой ссылке он не должен открываться.
        # Верифицированность самой категории здесь не проверяется — `get_by_id`
        # её не загружает; поиск её фильтрует через `is_public`.
        # Удалённый аккаунт компании — часть публичности наравне с публикацией
        # и категорией: товары такой компании сняты с витрины и из Typesense, и
        # по прямой ссылке карточка тоже не должна открываться. Флаги самого
        # товара при удалении аккаунта не трогаются (иначе восстановление в
        # грейсе не вернуло бы прежнее состояние), поэтому смотреть надо на
        # владельца.
        if public_only and (
            not product["is_published"]
            or not product["company_is_verified"]
            or product["category_id"] is None
            or product["company_user_deleted_at"] is not None
        ):
            raise ProductNotFound("Товар не найден")
        images, attrs, siblings = await asyncio.gather(
            self.product_repo.get_images(product_id),
            self.product_repo.get_attributes(product_id),
            self.product_repo.get_siblings(product_id, product["group_id"], active_only=active_variants_only),
        )
        return build_product_card(
            product,
            images=images,
            attributes=attrs,
            variants=siblings,
            company_full=True,
        )

    async def ungroup_product(self, product_id: int, current_user: dict) -> dict:
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])

        product = await self.product_repo.get_by_id(product_id)
        if not product:
            raise ProductNotFound("Товар не найден")

        current_group = await self.product_group_repo.get_by_id(product['group_id'])
        if not current_group:
            raise HTTPException(status_code=404, detail="Группа товаров не найдена")
        # Товар несопоставленной папки живёт в группе без категории, а новая
        # группа без категории не создаётся (`ProductGroupBase.category_id`
        # обязателен) — без этой проверки выделение падало бы в 500.
        if current_group['category_id'] is None:
            raise HTTPException(status_code=400, detail="Сначала выберите категорию")

        new_group = await self.product_group_repo.create_product_group(
            ProductGroupCreate(category_id=current_group['category_id'], company_id=current_group['company_id'])
        )

        update = ProductUpdate(product_group_id=new_group['id'])
        await self.product_repo.update(product_id, update)

        self._schedule_product_sync(product_id)
        return await self.get_product_by_id(product_id)

    async def update_product(self, product_id: int, product_update: ProductUpdate, current_user: dict) -> dict:
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])

        if product_update.product_group_id is not None and current_user['user_type'] == UserType.COMPANY:
            target_group = await self.product_group_repo.get_by_id(product_update.product_group_id)
            if not target_group:
                raise HTTPException(status_code=404, detail="Целевая группа товаров не найдена")
            company = await self.company_repo.get_by_user_id(current_user['id'])
            if target_group['company_id'] != company['id']:
                raise HTTPException(status_code=403, detail="Целевая группа принадлежит другой компании")

        update_dump = product_update.model_dump(exclude_unset=True)
        # Состояние до правки — для журнала действий: без него «сняли с витрины»
        # и «поправили описание» выглядят в истории одинаково. Читается один раз
        # и переиспользуется расчётом скидки ниже.
        current_product = await self.product_repo.get_by_id(product_id)
        if not current_product:
            raise ProductNotFound("Товар не найден")

        if 'old_price' in update_dump or 'price' in update_dump:
            new_price = update_dump.get('price', current_product['price'])
            new_old_price = update_dump.get('old_price', current_product['old_price'])

            if new_old_price and new_old_price > new_price:
                discount_percent = int(round(((new_old_price - new_price) / new_old_price) * 100))
            else:
                discount_percent = None
                new_old_price = None

            # Используем model_validate_assignment для правильного обновления
            product_update = product_update.model_copy(update={
                'discount_percent': discount_percent,
                'old_price': new_old_price
            })

        variation_axis_attributes = product_update.variation_axis_attributes

        # Помечаем ручную правку только когда товар редактирует сама компания-владелец
        # (право собственности проверено выше). Админ, правящий «за компанию», и импорт
        # метку не ставят — иначе отчёт по активности аккаунтов покажет нашу работу
        # как работу компании.
        mark_manual = current_user['user_type'] == UserType.COMPANY

        try:
            updated_id = await self.product_repo.update(product_id, product_update, mark_manual=mark_manual)
        except ProductExists as e:
            raise HTTPException(status_code=409, detail=str(e))

        if not updated_id:
            raise ProductNotFound("Товар не найден")

        # Оси вариации обновляются ДО проверки публикации, чтобы если пользователь
        # удаляет ось и одновременно публикует — валидация видела уже новые оси.
        if variation_axis_attributes is not None:
            product = await self.product_repo.get_by_id(product_id)
            group_id = product["group_id"]
            attr_id_map = await self.product_repo.get_or_create_attribute_ids_by_names(variation_axis_attributes)
            attr_ids = [attr_id_map[name] for name in variation_axis_attributes if name in attr_id_map]
            await self.product_group_repo.set_variation_attributes(group_id, attr_ids)

        # Проверка готовности к публикации — ПОСЛЕ сохранения атрибутов и осей,
        # чтобы изменения, переданные в том же запросе, уже были в БД.
        # При ошибке переводим в черновик вместо 422 — запрос проходит успешно,
        # фронтенд определяет авто-черновик по is_published=false в ответе.
        if product_update.is_published is True:
            try:
                await self._validate_can_publish(product_id)
            except HTTPException:
                await self.product_repo.update(product_id, ProductUpdate(is_published=False))

        self._schedule_product_sync(product_id)
        result = await self.get_product_by_id(product_id)
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            company_id=result.get("company_id"),
            metadata=build_changes(
                update_dump, entity=ActivityEntity.PRODUCT, before=current_product
            ),
        )
        return result

    async def delete_product(self, product_id: int, current_user: dict):
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])

        product = await self.product_repo.get_by_id(product_id)
        # Спрашиваем ДО удаления: строка связи с проектом уходит каскадом вместе
        # с товаром, и после удаления число товаров в документе проекта не
        # пересчитать. Оно так и осталось бы с этим товаром внутри.
        project_ids = await ts_sync.project_ids_with_products(
            self.product_repo.pool, [product_id]
        )
        await self.product_repo.delete(product_id)
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            company_id=product.get("company_id") if product else None,
        )
        asyncio.create_task(ts_sync.delete_product(product_id))
        if project_ids:
            ts_sync.schedule(ts_sync.resync_projects(self.product_repo.pool, project_ids))

    # --- Images ---

    async def upload_image_file(self, product_id: int, file: UploadFile, current_user: dict) -> dict:
        """Upload a product image from a user device."""
        allowed_content_types = {"image/jpeg", "image/png", "image/webp"}

        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])

        content_type = file.content_type or "image/jpeg"
        if content_type not in allowed_content_types:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP",
            )

        existing = await self.product_repo.get_images(product_id)
        if len(existing) >= _PRODUCT_IMAGE_LIMIT:
            raise HTTPException(
                status_code=400,
                detail="Нельзя загрузить более 8 фотографий для одного товара",
            )

        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        filename = f"product_{product_id}_{int(time.time())}.{ext}"

        result = await mediabucket_upload_stream(
            file=file,
            filename=filename,
            bucket=_PRODUCT_IMAGE_BUCKET,
            content_type=content_type,
            max_size=_PRODUCT_IMAGE_MAX_SIZE,
            generate_thumbnail=True,
        )

        image_url = result["public_url"]
        thumbnail_url = result["variants"].get("thumbnail")
        # Не привязалось (ошибка БД, лимит) — файл отдаём на освобождение, а не
        # стираем: ключ адресуется содержимым, и «только что загруженный» объект
        # мог уже лежать в бакете и стоять в чужой карточке.
        try:
            image = await self.product_repo.create_image_with_limit(
                product_id=product_id,
                image_url=image_url,
                thumbnail_url=thumbnail_url,
                max_images=_PRODUCT_IMAGE_LIMIT,
            )
        except Exception:
            schedule_release(self.product_repo.pool, image_url, thumbnail_url)
            raise
        if image is None:
            schedule_release(self.product_repo.pool, image_url, thumbnail_url)
            raise HTTPException(
                status_code=400,
                detail="Нельзя загрузить более 8 фотографий для одного товара",
            )

        if current_user['user_type'] == UserType.COMPANY:
            await self.product_repo.mark_manual_edit(product_id)

        self._schedule_product_sync(product_id)
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            metadata={"image_id": image["id"]},
        )
        return image

    async def upload_image_blob(self, file: UploadFile, current_user: dict) -> dict:
        """Загрузить фото товара, ещё не привязывая его ни к какому товару.

        Редактор зовёт это сразу, как фото выбрали или перетащили, — в том
        числе у нового товара, которого в БД ещё нет. Привязка идёт при
        сохранении через `attach_images`. В БД здесь не пишется ничего:
        брошенный файл — обычная сирота бакета, её подбирает
        scripts/cleanup_orphan_s3.py (ключи адресуются содержимым, повторная
        загрузка того же фото ничего не дублирует).
        """
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        content_type = file.content_type or "image/jpeg"
        if content_type not in _PRODUCT_IMAGE_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP",
            )

        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        result = await mediabucket_upload_stream(
            file=file,
            filename=f"product_user_{current_user['id']}_{int(time.time())}.{ext}",
            bucket=_PRODUCT_IMAGE_BUCKET,
            content_type=content_type,
            max_size=_PRODUCT_IMAGE_MAX_SIZE,
            generate_thumbnail=True,
        )
        image_url = result["public_url"]
        return {
            "image_url": image_url,
            "thumbnail_url": result["variants"].get("thumbnail") or image_url,
        }

    async def attach_images(self, product_id: int, images: list[dict], current_user: dict) -> list[dict]:
        """Привязать к товару фото, загруженные заранее (`upload_image_blob`).

        Новые фото встают в конец, в переданном порядке; всё или ничего, под
        тем же лимитом и той же блокировкой, что одиночная загрузка.
        Возвращает созданные записи — с их `id` редактор потом переставляет
        фото. Эмбеддинги для визуального поиска ставит в очередь репозиторий.
        """
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])
        elif await self.product_repo.get_by_id(product_id) is None:
            raise ProductNotFound("Товар не найден")

        check_own_images(images, _PRODUCT_IMAGE_BUCKET, url_key="image_url")
        # Между загрузкой и сохранением файл мог быть освобождён чужим удалением
        # того же фото — привязывать адрес без файла нельзя.
        if await missing_files(image["image_url"] for image in images):
            raise HTTPException(status_code=422, detail="Фото нужно загрузить заново: файл не найден")

        added = await self.product_repo.create_images_with_limit(product_id, images, _PRODUCT_IMAGE_LIMIT)
        if added is None:
            raise HTTPException(status_code=400, detail=_IMAGE_LIMIT_DETAIL)

        if current_user['user_type'] == UserType.COMPANY:
            await self.product_repo.mark_manual_edit(product_id)

        self._schedule_product_sync(product_id)
        image_ids = [image["id"] for image in added]
        logger.info(f"attach_images | product_id={product_id} image_ids={image_ids}")
        # Одно событие на сохранение, а не на фото: операция в журнале —
        # «добавил фотографии к товару», восемь строк подряд читались бы как
        # восемь действий.
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            metadata={"image_ids": image_ids},
        )
        return added

    async def get_images(self, product_id: int) -> list[dict]:
        images = await self.product_repo.get_images(product_id)
        return [dict(img) for img in images]

    async def reorder_images(self, product_id: int, items: list[dict], current_user: dict) -> list[dict]:
        """Переупорядочить изображения товара."""
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])

        rows = await self.product_repo.update_images_order(product_id, items)

        if current_user['user_type'] == UserType.COMPANY:
            await self.product_repo.mark_manual_edit(product_id)

        self._schedule_product_sync(product_id)
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.REORDERED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            metadata={"images": len(rows)},
        )
        return [dict(r) for r in rows]

    async def reorder_attributes(self, product_id: int, items: list[dict], current_user: dict) -> dict:
        """Переупорядочить атрибуты товара."""
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(product_id, current_user['id'])

        rows = await self.product_repo.reorder_attributes(product_id, items)

        if current_user['user_type'] == UserType.COMPANY:
            await self.product_repo.mark_manual_edit(product_id)

        return [
            {
                "id": r["id"],
                "attribute_name": r["attribute_name"],
                "display_value": r["display_value"],
                "sort_order": r["sort_order"],
            }
            for r in rows
        ]

    async def delete_image(self, image_id: int, current_user: dict):
        if current_user['user_type'] not in [UserType.ADMIN, UserType.COMPANY]:
            raise HTTPException(status_code=403, detail="Недостаточно прав")

        image = await self.product_repo.get_image_by_id(image_id)
        if not image:
            raise HTTPException(status_code=404, detail="Изображение не найдено")

        if current_user['user_type'] == UserType.COMPANY:
            await self._verify_product_ownership(image['product_id'], current_user['id'])

        product_id = image['product_id']
        await self.product_repo.delete_image(image_id)
        # Файл уходит, только если он больше ничей: то же фото производителя
        # стоит у другого поставщика и у вариантов этого же товара — один
        # объект на всех (см. services/file_release.py).
        schedule_release(self.product_repo.pool, image.get("image_url"), image.get("thumbnail_url"))

        if current_user['user_type'] == UserType.COMPANY:
            await self.product_repo.mark_manual_edit(product_id)

        self._schedule_product_sync(product_id)
        await record_user_activity(
            self.product_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.IMAGE_REMOVED,
            entity_type=ActivityEntity.PRODUCT,
            entity_id=product_id,
            metadata={"image_id": image_id},
        )
