import time
from decimal import Decimal
from enum import Enum

from fastapi import HTTPException, UploadFile

from app.clients.s3 import rotate_file as mb_rotate
from app.clients.s3 import upload_image as mb_upload
from app.clients.s3 import upload_image_stream as mb_upload_stream
from app.exceptions import (
    AlreadyExistsError,
    ForbiddenError,
    NotFoundError,
    SpecialistNotFound,
    ValidationError,
)
from app.models.activity import ActivityAction, ActivityEntity
from app.models.projects import MAX_PROJECT_IMAGES, MAX_PROJECT_PLANS
from app.repositories.projects import ProjectRepository
from app.services.activity import record_user_activity
from app.services.feed.quality import recompute_project_quality
from app.services.file_release import missing_files, schedule_release
from app.typesense.sync import (
    delete_project as ts_delete_project,
)
from app.typesense.sync import (
    fetch_and_upsert_project,
    fetch_and_upsert_specialist,
    schedule,
)
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger
from app.utils.short_code import build_share_url
from app.utils.uploaded_images import check_own_images, check_own_plans

logger = get_logger("services.projects")

_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAX_IMAGE_SIZE = 20 * 1024 * 1024  # 20 МБ
_IMAGE_BUCKET = "projects"
# Project and curated-interior cards are displayed large on DPR 3 screens.
# A 16:9 source becomes an exact 1440x810 WebP thumbnail.
_PROJECT_IMAGE_THUMB_SIZE = 1440
_PLAN_BUCKET = "project-plans"
_PLAN_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
_PLAN_ALLOWED_TYPES = _PLAN_IMAGE_TYPES | {"application/pdf"}
_MAX_PLAN_SIZE = 50 * 1024 * 1024  # 50 МБ
_IMAGE_LIMIT_DETAIL = (
    f"Нельзя загрузить более {MAX_PROJECT_IMAGES} фотографий для одного проекта"
)
_PLAN_LIMIT_DETAIL = (
    f"Нельзя загрузить более {MAX_PROJECT_PLANS} файлов планировки для одного проекта"
)


class ProjectNotFound(NotFoundError):
    """Проект не найден"""
    pass


class AttributeTypeNotFound(NotFoundError):
    """Тип атрибута проекта не найден"""
    pass


class AttributeTypeAlreadyExists(AlreadyExistsError):
    """Тип атрибута проекта с таким именем уже существует"""
    pass


class ProjectService:
    def __init__(self, repo: ProjectRepository):
        self.repo = repo

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    async def _resolve_specialist(self, user_id: int) -> dict:
        """
        Получить запись специалиста по user_id текущего пользователя.

        Выбрасывает SpecialistNotFound, если запись не существует или удалена.
        """
        specialist = await self.repo.get_specialist_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста не найдена")
        return specialist

    async def _get_project_for_write(self, project_id: int) -> dict:
        """
        Получить проект по ID для write-операций (без фильтра по статусу).

        Выбрасывает ProjectNotFound, если проект не существует или удалён.
        """
        project = await self.repo.get_by_id_raw(project_id)
        if project is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")
        return project

    async def _check_ownership(
        self, project: dict, specialist_id: int
    ) -> None:
        """
        Проверить, что проект принадлежит специалисту.

        Выбрасывает ForbiddenError, если specialist_id не совпадает.
        """
        if project["specialist_id"] != specialist_id:
            raise ForbiddenError("Нет прав на редактирование этого проекта")

    @staticmethod
    def _normalize_technologies(values: list[str] | None) -> list[str]:
        """Нормализовать список технологий: trim, убрать пустые и дубли с сохранением порядка."""
        if not values:
            return []
        result: list[str] = []
        seen: set[str] = set()
        for raw in values:
            value = raw.strip()
            if not value or value in seen:
                continue
            seen.add(value)
            result.append(value)
        return result

    def _schedule_typesense_project_sync(
        self,
        project_id: int,
        specialist_ids: list[int | None] | None = None,
    ) -> None:
        schedule(fetch_and_upsert_project(self.repo.pool, project_id))
        # Балл заполненности для ленты считается из тех же правок, что и
        # документ индекса; одна точка, чтобы новый путь записи не забыл.
        schedule(recompute_project_quality(self.repo.pool, project_id))
        if not specialist_ids:
            return
        seen: set[int] = set()
        for specialist_id in specialist_ids:
            if specialist_id is None or specialist_id in seen:
                continue
            seen.add(specialist_id)
            schedule(fetch_and_upsert_specialist(self.repo.pool, specialist_id))

    def _schedule_typesense_project_delete(
        self,
        project_id: int,
        specialist_ids: list[int | None] | None = None,
    ) -> None:
        schedule(ts_delete_project(self.repo.pool, project_id))
        if not specialist_ids:
            return
        seen: set[int] = set()
        for specialist_id in specialist_ids:
            if specialist_id is None or specialist_id in seen:
                continue
            seen.add(specialist_id)
            schedule(fetch_and_upsert_specialist(self.repo.pool, specialist_id))

    # -------------------------------------------------------------------------
    # Public read endpoints
    # -------------------------------------------------------------------------

    async def list_projects(
        self,
        page: int = 1,
        page_size: int = 20,
        project_type: str | None = None,
        specialist_id: int | None = None,
    ) -> dict:
        """
        Постраничный список опубликованных проектов.

        Возвращает словарь с полями items, total, page, page_size.
        """
        offset = (page - 1) * page_size

        items, total = await self.repo.list_projects(
            project_type=project_type,
            specialist_id=specialist_id,
            limit=page_size,
            offset=offset,
        )

        logger.debug(
            f"list_projects | page={page} page_size={page_size} "
            f"type={project_type} specialist_id={specialist_id} total={total}"
        )

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def get_project_by_id(self, project_id: int) -> dict:
        """
        Получить полную карточку проекта (только опубликованные).

        Выбрасывает ProjectNotFound, если проект не существует или удалён.
        """
        project = await self.repo.get_by_id(project_id)
        if project is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        project["share_url"] = build_share_url("interior", project_id)
        logger.debug(f"get_project_by_id | id={project_id}")
        return project

    # -------------------------------------------------------------------------
    # Admin read
    # -------------------------------------------------------------------------

    async def admin_get_project(self, project_id: int) -> dict:
        """Получить полную карточку любого проекта без фильтра по статусу (только для admin)."""
        project = await self.repo.get_by_id_full(project_id)
        if project is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")
        project["share_url"] = build_share_url("interior", project_id)
        return project

    async def list_admin_projects(
        self,
        page: int = 1,
        page_size: int = 20,
        project_type: str | None = None,
        is_published: bool | None = None,
        created_by_admin: bool | None = None,
    ) -> dict:
        """Получить все проекты для админки, включая черновики."""
        items, total = await self.repo.list_admin_projects(
            project_type=project_type,
            is_published=is_published,
            created_by_admin=created_by_admin,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        return {"items": items, "total": total, "page": page, "page_size": page_size}

    # -------------------------------------------------------------------------
    # Specialist self-service (/me/)
    # -------------------------------------------------------------------------

    async def list_my_projects(
        self,
        user_id: int,
        page: int = 1,
        page_size: int = 20,
        project_type: str | None = None,
    ) -> dict:
        """
        Список всех проектов текущего специалиста (все статусы).

        Выбрасывает SpecialistNotFound, если специалист-запись не найдена.
        """
        specialist = await self._resolve_specialist(user_id)
        offset = (page - 1) * page_size

        items, total = await self.repo.list_my_projects(
            specialist_id=specialist["id"],
            project_type=project_type,
            limit=page_size,
            offset=offset,
        )

        logger.debug(
            f"list_my_projects | specialist_id={specialist['id']} "
            f"page={page} page_size={page_size} type={project_type} total={total}"
        )

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    _OBJECT_FIELDS = (
        "object_city_id",
        "residential_complex_id",
        "area_m2",
        "rooms_count",
        "object_type",
        "realization",
    )

    async def _object_fields(self, data, existing: dict | None = None) -> dict:
        """Поля объекта из запроса — только присланные, null стирает значение.

        ЖК должен быть в справочнике и активен (уже стоящий у проекта
        выключенный ЖК не мешает править остальное). Город ЖК и город объекта
        совпадают: если город не прислан, он берётся у ЖК; если прислан другой —
        ошибка, а не молчаливая подмена.
        """
        provided = data.model_fields_set
        fields: dict = {}
        for name in self._OBJECT_FIELDS:
            if name not in provided:
                continue
            value = getattr(data, name)
            if isinstance(value, Enum):
                value = value.value
            if name == "area_m2" and value is not None:
                value = Decimal(str(round(value, 1)))
            fields[name] = value

        if fields.get("object_city_id") is not None and not await self.repo.city_exists(
            fields["object_city_id"]
        ):
            raise ValidationError(f"Город с ID {fields['object_city_id']} не найден")

        rc_id = fields.get("residential_complex_id")
        if rc_id is not None:
            rc = await self.repo.get_residential_complex(rc_id)
            unchanged = existing is not None and existing.get("residential_complex_id") == rc_id
            if rc is None or (not rc["is_active"] and not unchanged):
                raise ValidationError(f"Жилой комплекс с ID {rc_id} не найден")
            if "object_city_id" in fields:
                city_id = fields["object_city_id"]
            else:
                city_id = (existing or {}).get("object_city_id")
                if city_id is None:
                    fields["object_city_id"] = city_id = rc["city_id"]
            if city_id != rc["city_id"]:
                raise ValidationError("Жилой комплекс находится в другом городе, чем объект")
        elif (
            "object_city_id" in fields
            and existing
            and existing.get("residential_complex_id")
            and "residential_complex_id" not in fields
        ):
            rc = await self.repo.get_residential_complex(existing["residential_complex_id"])
            if rc is not None and rc["city_id"] != fields["object_city_id"]:
                raise ValidationError(
                    "Город объекта не совпадает с городом жилого комплекса — уберите или смените ЖК"
                )
        return fields

    async def create_my_project(self, user_id: int, data) -> dict:
        """
        Создать проект для текущего специалиста.

        specialist_id проставляется автоматически из JWT.
        Выбрасывает SpecialistNotFound, если специалист-запись не найдена.
        """
        specialist = await self._resolve_specialist(user_id)

        payload = {
            "name": data.name,
            "type": data.type.value,
            "is_active": True,
            "is_published": False,
            "is_idea": data.is_idea,
            "specialist_id": specialist["id"],
        }
        if data.description is not None:
            payload["description"] = data.description
        payload.update(
            {k: v for k, v in (await self._object_fields(data)).items() if v is not None}
        )

        project = await self.repo.create_project(payload)
        technologies = self._normalize_technologies(data.technologies)
        if technologies:
            await self.repo.replace_technologies(project["id"], technologies)
            project = await self.repo.get_by_id_full(project["id"])
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project["id"],
            specialist_id=specialist["id"],
            metadata={"is_idea": data.is_idea},
        )
        logger.info(
            f"create_my_project | specialist_id={specialist['id']} "
            f"project_id={project['id']} name={project['name']}"
        )
        self._schedule_typesense_project_sync(project["id"], [project.get("specialist_id")])
        return project

    async def get_my_project(self, user_id: int, project_id: int) -> dict:
        """
        Получить проект текущего специалиста по ID (любой статус).

        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        project = await self.repo.get_by_id_full(project_id)
        if project is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        project["share_url"] = build_share_url("interior", project_id)
        logger.debug(
            f"get_my_project | specialist_id={specialist['id']} project_id={project_id}"
        )
        return project

    async def update_my_project(self, user_id: int, project_id: int, data) -> dict:
        """
        Обновить проект текущего специалиста.

        Выбрасывает SpecialistNotFound, ProjectNotFound, ForbiddenError или ValidationError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        fields = {}
        if data.name is not None:
            fields["name"] = data.name
        if data.description is not None:
            fields["description"] = data.description
        if data.type is not None:
            fields["type"] = data.type.value
        if data.is_published is not None:
            fields["is_published"] = data.is_published
        fields.update(await self._object_fields(data, existing=project_raw))

        has_technologies_update = data.technologies is not None
        if not fields and not has_technologies_update:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        if fields:
            result = await self.repo.update_project(project_id, fields, mark_manual=True)
            if result is None:
                raise ProjectNotFound(f"Проект с ID {project_id} не найден")
        else:
            result = await self.repo.get_by_id_full(project_id)
            if result is None:
                raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        if has_technologies_update:
            technologies = self._normalize_technologies(data.technologies)
            await self.repo.replace_technologies(project_id, technologies)
            if not fields:
                await self.repo.mark_manual_edit(project_id)
            result = await self.repo.get_by_id_full(project_id)
            if result is None:
                raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project_id,
            specialist_id=specialist["id"],
            metadata=build_changes(
                fields,
                entity=ActivityEntity.PROJECT,
                before=project_raw,
                extra={"technologies": has_technologies_update},
            ),
        )
        logger.info(
            f"update_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} fields={list(fields.keys())}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        return result

    async def delete_my_project(self, user_id: int, project_id: int) -> None:
        """
        Мягкое удаление проекта текущего специалиста.

        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        deleted = await self.repo.soft_delete_project(project_id)
        if not deleted:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project_id,
            specialist_id=specialist["id"],
        )
        logger.info(
            f"delete_my_project | specialist_id={specialist['id']} project_id={project_id}"
        )
        self._schedule_typesense_project_delete(project_id, [specialist["id"]])

    async def add_products_to_my_project(
        self, user_id: int, project_id: int, product_ids: list[int]
    ) -> dict:
        """
        Добавить товары в проект текущего специалиста.

        Проверяет существование всех product_ids в БД.
        Выбрасывает SpecialistNotFound, ProjectNotFound, ForbiddenError или ValidationError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        missing = await self.repo.validate_product_ids(product_ids)
        if missing:
            raise ValidationError(
                f"Товары с ID не найдены: {missing}"
            )

        added = await self.repo.add_products_to_project(project_id, product_ids)
        await self.repo.mark_manual_edit(project_id)
        logger.info(
            f"add_products_to_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} requested={len(product_ids)} added={added}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        return {"ok": True, "added": added}

    async def remove_product_from_my_project(
        self, user_id: int, project_id: int, product_id: int
    ) -> None:
        """
        Удалить товар из проекта текущего специалиста.

        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        removed = await self.repo.remove_product_from_project(project_id, product_id)
        if not removed:
            raise ValidationError(
                f"Товар с ID {product_id} не найден в проекте {project_id}"
            )
        await self.repo.mark_manual_edit(project_id)

        logger.info(
            f"remove_product_from_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} product_id={product_id}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])

    async def set_products_for_my_project(
        self, user_id: int, project_id: int, product_ids: list[int]
    ) -> list[dict]:
        """
        Полностью заменить список товаров проекта текущего специалиста.

        Выбрасывает SpecialistNotFound, ProjectNotFound, ForbiddenError или ValidationError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        if product_ids:
            missing = await self.repo.validate_product_ids(product_ids)
            if missing:
                raise ValidationError(
                    f"Товары с ID не найдены: {missing}"
                )

        result = await self.repo.replace_products(project_id, product_ids)
        await self.repo.mark_manual_edit(project_id)
        logger.info(
            f"set_products_for_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} count={len(product_ids)}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        return result

    async def set_attributes_for_my_project(
        self, user_id: int, project_id: int, attributes: list[dict]
    ) -> list[dict]:
        """
        Полностью заменить атрибуты проекта текущего специалиста.

        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        result = await self.repo.replace_attributes(project_id, attributes)
        await self.repo.mark_manual_edit(project_id)
        logger.info(
            f"set_attributes_for_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} count={len(attributes)}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        return result

    # -------------------------------------------------------------------------
    # Admin project CRUD
    # -------------------------------------------------------------------------

    async def _record_admin_write(
        self,
        action: ActivityAction,
        project_id: int,
        specialist_id: int | None,
        metadata: dict | None = None,
    ) -> None:
        """Запись правки проекта админом в историю специалиста-владельца.

        Админ в сигнатуры этих методов не приходит: актор берётся из сессии.
        Владелец — специалист проекта, у платформенного интерьера его нет.
        """
        await record_user_activity(
            self.repo.pool,
            action=action,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project_id,
            specialist_id=specialist_id,
            metadata=metadata,
        )

    async def admin_create_project(self, data) -> dict:
        """Создать проект или сборочный интерьер (от редакции или от имени специалиста)."""
        is_editorial = data.specialist_id is None
        author_name = (data.author_name or "").strip() or None
        if is_editorial and not author_name:
            raise ValidationError("Укажите имя автора интерьера")
        if data.specialist_id is not None:
            specialist = await self.repo.get_specialist_by_id(data.specialist_id)
            if specialist is None:
                raise ValidationError(f"Специалист с ID {data.specialist_id} не найден")

        # Редакционные записи всегда сборочные интерьеры; от имени специалиста
        # админ может создавать как обычный проект (is_idea=False), так и
        # сборочный интерьер (is_idea=True).
        is_idea = True if is_editorial else bool(data.is_idea)
        product_ids = list(dict.fromkeys(data.product_ids)) if is_idea else []
        if data.is_published and is_idea and not product_ids:
            raise ValidationError(
                "Для публикации сборочного интерьера добавьте хотя бы один товар"
            )
        if product_ids:
            missing = await self.repo.validate_product_ids(product_ids)
            if missing:
                raise ValidationError(f"Товары с ID не найдены: {missing}")

        payload = {
            "name": data.name,
            "description": data.description,
            "type": data.type.value,
            "is_active": data.is_active,
            "is_published": data.is_published,
            "is_idea": is_idea,
            "specialist_id": data.specialist_id,
            "author_name": author_name if is_editorial else None,
            "created_by_admin": is_editorial,
        }
        payload.update(
            {k: v for k, v in (await self._object_fields(data)).items() if v is not None}
        )
        project = await self.repo.create_project(payload)
        if product_ids:
            await self.repo.replace_products(project["id"], product_ids)
        technologies = self._normalize_technologies(data.technologies)
        if technologies:
            await self.repo.replace_technologies(project["id"], technologies)
        project = await self.repo.get_by_id_full(project["id"])
        await self._record_admin_write(
            ActivityAction.CREATED,
            project["id"],
            data.specialist_id,
            {
                "created_by_admin": is_editorial,
                "is_idea": is_idea,
                "products": len(product_ids),
            },
        )
        logger.info(
            f"admin_create_project | project_id={project['id']} "
            f"name={project['name']} specialist_id={data.specialist_id} is_idea={is_idea}"
        )
        self._schedule_typesense_project_sync(project["id"], [project.get("specialist_id")])
        return project

    async def admin_update_project(self, project_id: int, data) -> dict:
        """Обновить проект; null в specialist_id явно отвязывает специалиста."""
        existing = await self.repo.get_by_id_full(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        provided = data.model_fields_set
        fields: dict = {}
        if "name" in provided:
            if not data.name:
                raise ValidationError("Укажите название проекта")
            fields["name"] = data.name
        if "description" in provided:
            fields["description"] = data.description
        if "type" in provided:
            if data.type is None:
                raise ValidationError("Укажите тип проекта")
            fields["type"] = data.type.value
        for field_name in ("is_active", "is_published", "is_idea"):
            if field_name in provided:
                value = getattr(data, field_name)
                if value is None:
                    raise ValidationError(f"Поле {field_name} не может быть null")
                fields[field_name] = value
        if "specialist_id" in provided:
            if data.specialist_id is not None:
                specialist = await self.repo.get_specialist_by_id(data.specialist_id)
                if specialist is None:
                    raise ValidationError(f"Специалист с ID {data.specialist_id} не найден")
            fields["specialist_id"] = data.specialist_id
        if "author_name" in provided:
            author_name = (data.author_name or "").strip()
            if not author_name:
                raise ValidationError("Укажите имя автора интерьера")
            fields["author_name"] = author_name
        fields.update(await self._object_fields(data, existing=existing))

        effective_is_idea = fields.get("is_idea", existing.get("is_idea"))
        if (
            data.is_published is True
            and (existing.get("created_by_admin") or effective_is_idea)
            and not existing.get("products")
        ):
            raise ValidationError(
                "Для публикации сборочного интерьера добавьте хотя бы один товар"
            )

        if existing.get("created_by_admin") and data.is_idea is False:
            raise ValidationError("У сборочного интерьера is_idea всегда должен быть true")
        has_technologies_update = "technologies" in provided
        if not fields and not has_technologies_update:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        if fields:
            result = await self.repo.update_project(project_id, fields)
        else:
            result = existing
        if result is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        if has_technologies_update:
            technologies = self._normalize_technologies(data.technologies)
            await self.repo.replace_technologies(project_id, technologies)
            result = await self.repo.get_by_id_full(project_id)
            if result is None:
                raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        # Владелец — тот, у кого проект после правки: при переносе смена видна
        # в changes.specialist_id, а сам проект ищут в истории нового владельца.
        await self._record_admin_write(
            ActivityAction.UPDATED,
            project_id,
            result.get("specialist_id"),
            build_changes(
                fields,
                entity=ActivityEntity.PROJECT,
                before=existing,
                extra={"technologies": has_technologies_update},
            ),
        )
        logger.info(f"admin_update_project | project_id={project_id} fields={list(fields)}")
        self._schedule_typesense_project_sync(
            project_id,
            [existing.get("specialist_id"), result.get("specialist_id")],
        )
        return result

    async def admin_delete_project(self, project_id: int) -> None:
        """
        Мягкое удаление любого проекта от имени администратора.

        Выбрасывает ProjectNotFound, если проект не существует или уже удалён.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        deleted = await self.repo.soft_delete_project(project_id)
        if not deleted:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")
        await self._record_admin_write(
            ActivityAction.DELETED, project_id, existing.get("specialist_id")
        )
        logger.info(f"admin_delete_project | project_id={project_id}")
        self._schedule_typesense_project_delete(project_id, [existing.get("specialist_id")])

    async def admin_add_products(
        self, project_id: int, product_ids: list[int]
    ) -> dict:
        """
        Добавить товары в проект от имени администратора.

        Выбрасывает ProjectNotFound или ValidationError.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        missing = await self.repo.validate_product_ids(product_ids)
        if missing:
            raise ValidationError(f"Товары с ID не найдены: {missing}")

        added = await self.repo.add_products_to_project(project_id, product_ids)
        await self._record_admin_write(
            ActivityAction.UPDATED,
            project_id,
            existing.get("specialist_id"),
            {"products_added": added},
        )
        logger.info(
            f"admin_add_products | project_id={project_id} "
            f"requested={len(product_ids)} added={added}"
        )
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])
        return {"ok": True, "added": added}

    async def admin_remove_product(self, project_id: int, product_id: int) -> None:
        """
        Удалить товар из проекта от имени администратора.

        Выбрасывает ProjectNotFound или ValidationError.
        """
        existing = await self.repo.get_by_id_full(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")
        if (
            (existing.get("created_by_admin") or existing.get("is_idea"))
            and existing.get("is_published")
            and len(existing.get("products", [])) <= 1
        ):
            raise ValidationError(
                "Опубликованный сборочный интерьер должен содержать хотя бы один товар"
            )

        removed = await self.repo.remove_product_from_project(project_id, product_id)
        if not removed:
            raise ValidationError(
                f"Товар с ID {product_id} не найден в проекте {project_id}"
            )

        await self._record_admin_write(
            ActivityAction.UPDATED,
            project_id,
            existing.get("specialist_id"),
            {"product_removed": product_id},
        )
        logger.info(
            f"admin_remove_product | project_id={project_id} product_id={product_id}"
        )
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])

    async def admin_set_products(
        self, project_id: int, product_ids: list[int]
    ) -> list[dict]:
        """
        Полностью заменить товары в проекте от имени администратора.

        Выбрасывает ProjectNotFound или ValidationError.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        if (
            not product_ids
            and (existing.get("created_by_admin") or existing.get("is_idea"))
            and existing.get("is_published")
        ):
            raise ValidationError(
                "Опубликованный сборочный интерьер должен содержать хотя бы один товар"
            )

        if product_ids:
            missing = await self.repo.validate_product_ids(product_ids)
            if missing:
                raise ValidationError(f"Товары с ID не найдены: {missing}")

        result = await self.repo.replace_products(project_id, product_ids)
        await self._record_admin_write(
            ActivityAction.UPDATED,
            project_id,
            existing.get("specialist_id"),
            {"products": len(product_ids)},
        )
        logger.info(
            f"admin_set_products | project_id={project_id} "
            f"requested={len(product_ids)}"
        )
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])
        return result

    async def admin_set_attributes(
        self, project_id: int, attributes: list[dict]
    ) -> list[dict]:
        """
        Полностью заменить атрибуты любого проекта от имени администратора.

        Выбрасывает ProjectNotFound, если проект не существует или удалён.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        result = await self.repo.replace_attributes(project_id, attributes)
        await self._record_admin_write(
            ActivityAction.UPDATED,
            project_id,
            existing.get("specialist_id"),
            {"attributes": len(attributes)},
        )
        logger.info(
            f"admin_set_attributes | project_id={project_id} count={len(attributes)}"
        )
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])
        return result

    # -------------------------------------------------------------------------
    # Image management — specialist self-service
    # -------------------------------------------------------------------------

    async def upload_image_to_my_project(
        self, user_id: int, project_id: int, file: UploadFile
    ) -> dict:
        """
        Загрузить фото проекта с устройства пользователя.

        Валидирует тип и размер файла, загружает в MediaBucket,
        сохраняет URL в БД. sort_order = max существующий + 1.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        content_type = file.content_type or "image/jpeg"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP",
            )

        existing = await self.repo._get_images(project_id)
        if len(existing) >= MAX_PROJECT_IMAGES:
            raise HTTPException(status_code=400, detail=_IMAGE_LIMIT_DETAIL)

        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        filename = f"project_{project_id}_{int(time.time())}.{ext}"

        mb_result = await mb_upload_stream(
            file=file,
            filename=filename,
            bucket=_IMAGE_BUCKET,
            content_type=content_type,
            max_size=_MAX_IMAGE_SIZE,
            generate_thumbnail=True,
            thumbnail_size=_PROJECT_IMAGE_THUMB_SIZE,
        )

        image_url = mb_result["public_url"]
        thumbnail_url = mb_result["variants"].get("thumbnail", mb_result["public_url"])
        # Если строка не записалась, файл уходит на освобождение, а не под
        # удаление: ключ адресуется содержимым, и тот же объект мог секунду
        # назад привязать другой проект через `upload_image_file`.
        try:
            image = await self.repo.add_image_with_limit(
                project_id=project_id,
                image_url=image_url,
                thumbnail_url=thumbnail_url,
                max_images=MAX_PROJECT_IMAGES,
            )
        except Exception:
            schedule_release(self.repo.pool, image_url, thumbnail_url)
            raise
        if image is None:
            schedule_release(self.repo.pool, image_url, thumbnail_url)
            raise HTTPException(status_code=400, detail=_IMAGE_LIMIT_DETAIL)
        await self.repo.mark_manual_edit(project_id)

        logger.info(
            f"upload_image_to_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} image_id={image['id']}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project_id,
            specialist_id=specialist["id"],
            metadata={"image_id": image["id"]},
        )
        return image

    async def upload_image_file(self, user_id: int, file: UploadFile) -> dict:
        """
        Загрузить фото проекта, ещё не привязывая его ни к какому проекту.

        Редактор зовёт это сразу, как только фото выбрали или перетащили, — в
        том числе у нового проекта, которого в БД ещё нет. Привязка идёт при
        сохранении через `attach_images_to_my_project`. В БД здесь не пишется
        ничего: брошенный файл — обычная сирота бакета, её подбирает
        scripts/cleanup_orphan_s3.py (ключи адресуются содержимым, повторная
        загрузка того же фото ничего не дублирует).
        Выбрасывает SpecialistNotFound — фото проектов грузят только специалисты.
        """
        specialist = await self._resolve_specialist(user_id)
        return await self._store_image_file(file, f"specialist_{specialist['id']}")

    async def admin_upload_image_file(self, file: UploadFile) -> dict:
        """То же, что `upload_image_file`, для админского редактора: проекта
        может ещё не быть, а у интерьера редакции нет и специалиста."""
        return await self._store_image_file(file, "admin")

    async def _store_image_file(self, file: UploadFile, owner_label: str) -> dict:
        """Фото в бакет без записи в БД; адреса — для привязки при сохранении."""
        content_type = file.content_type or "image/jpeg"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP",
            )

        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        mb_result = await mb_upload_stream(
            file=file,
            filename=f"{owner_label}_{int(time.time())}.{ext}",
            bucket=_IMAGE_BUCKET,
            content_type=content_type,
            max_size=_MAX_IMAGE_SIZE,
            generate_thumbnail=True,
            thumbnail_size=_PROJECT_IMAGE_THUMB_SIZE,
        )
        image_url = mb_result["public_url"]
        return {
            "image_url": image_url,
            "thumbnail_url": mb_result["variants"].get("thumbnail", image_url),
        }

    async def _add_uploaded_images(self, project_id: int, images: list[dict]) -> list[dict]:
        """Проверить заранее загруженные адреса и привязать их одним запросом.

        Общая часть кабинета и админки; права проверяет вызывающий.
        """
        check_own_images(images, _IMAGE_BUCKET, url_key="image_url")
        # Между загрузкой и сохранением файл мог быть освобождён чужим удалением
        # того же фото — привязывать адрес без файла нельзя.
        if await missing_files(image["image_url"] for image in images):
            raise HTTPException(status_code=422, detail="Фото нужно загрузить заново: файл не найден")

        added = await self.repo.add_images_with_limit(project_id, images, MAX_PROJECT_IMAGES)
        if added is None:
            raise HTTPException(status_code=400, detail=_IMAGE_LIMIT_DETAIL)
        return added

    async def attach_images_to_my_project(
        self, user_id: int, project_id: int, images: list[dict]
    ) -> list[dict]:
        """
        Привязать к проекту фото, загруженные заранее (`upload_image_file`).

        Новые фото встают в конец, в переданном порядке; всё или ничего, под
        тем же лимитом в 20 фото. Возвращает созданные записи — с их `id`
        редактор потом поворачивает и переставляет фото.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])
        added = await self._add_uploaded_images(project_id, images)
        await self.repo.mark_manual_edit(project_id)

        image_ids = [image["id"] for image in added]
        logger.info(
            f"attach_images_to_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} image_ids={image_ids}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        # Одно событие на сохранение, а не на фото: в журнале операция —
        # «добавил фотографии к проекту», и двадцать строк подряд читались бы
        # как двадцать действий.
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project_id,
            specialist_id=specialist["id"],
            metadata={"image_ids": image_ids},
        )
        return added

    async def delete_image_from_my_project(
        self, user_id: int, project_id: int, image_id: int
    ) -> None:
        """
        Удалить изображение из проекта текущего специалиста.

        Файл уходит из бакета, только если он больше ничей, и не сразу. Ключи
        адресуются содержимым, и тот же объект может стоять в другом проекте
        или быть только что загружен в эту же форму заново (фото грузятся до
        сохранения, а удаления при сохранении идут раньше привязки): стерев его
        здесь же, привязали бы следом адрес без файла. Выдержка и проверка
        ссылок — в services/file_release.py.
        Выбрасывает SpecialistNotFound, ProjectNotFound, ForbiddenError или ValidationError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        image = await self.repo.get_image_by_id(image_id)
        if image is None or image["project_id"] != project_id:
            raise ValidationError(
                f"Изображение с ID {image_id} не найдено в проекте {project_id}"
            )

        deleted = await self.repo.delete_image(image_id)
        if not deleted:
            raise ValidationError(
                f"Изображение с ID {image_id} не найдено в проекте {project_id}"
            )
        schedule_release(self.repo.pool, image.get("image_url"), image.get("thumbnail_url"))
        await self.repo.mark_manual_edit(project_id)

        logger.info(
            f"delete_image_from_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} image_id={image_id}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.IMAGE_REMOVED,
            entity_type=ActivityEntity.PROJECT,
            entity_id=project_id,
            specialist_id=specialist["id"],
            metadata={"image_id": image_id},
        )

    async def reorder_images_my_project(
        self, user_id: int, project_id: int, items: list[dict]
    ) -> list[dict]:
        """
        Переупорядочить изображения проекта текущего специалиста.

        items — список {"id": int, "sort_order": int}.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        result = await self.repo.update_images_order(project_id, items)
        await self.repo.mark_manual_edit(project_id)
        logger.info(
            f"reorder_images_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} count={len(items)}"
        )
        self._schedule_typesense_project_sync(project_id, [specialist["id"]])
        return result

    # -------------------------------------------------------------------------
    # Image rotation — shared core + specialist
    # -------------------------------------------------------------------------

    async def _rotate_image_file(
        self, project_id: int, image: dict, degrees: int, specialist_ids: list
    ) -> dict:
        """Повернуть фото на месте через MediaBucket.

        URL не меняется (MediaBucket перезаписывает оригинал и превью у себя),
        поэтому БД править не нужно — id, sort_order и URL-ы сохраняются.
        Возвращает ту же запись изображения.
        """
        ok = await mb_rotate(image["image_url"], degrees)
        if not ok:
            raise ValidationError(
                f"Не удалось повернуть изображение с ID {image['id']}"
            )

        logger.info(
            f"rotate_image | project_id={project_id} image_id={image['id']} degrees={degrees}"
        )
        self._schedule_typesense_project_sync(project_id, specialist_ids)
        return image

    async def rotate_image_in_my_project(
        self, user_id: int, project_id: int, image_id: int, degrees: int
    ) -> dict:
        """Повернуть фото в проекте текущего специалиста."""
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        image = await self.repo.get_image_by_id(image_id)
        if image is None or image["project_id"] != project_id:
            raise ValidationError(
                f"Изображение с ID {image_id} не найдено в проекте {project_id}"
            )

        result = await self._rotate_image_file(
            project_id, image, degrees, [specialist["id"]]
        )
        await self.repo.mark_manual_edit(project_id)
        return result

    # -------------------------------------------------------------------------
    # Image management — admin
    # -------------------------------------------------------------------------

    async def admin_upload_image(self, project_id: int, file: UploadFile) -> dict:
        """
        Загрузить фото к любому проекту от имени администратора.

        Выбрасывает ProjectNotFound, если проект не существует или удалён.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        content_type = file.content_type or "image/jpeg"
        if content_type not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP",
            )

        file_bytes = await file.read()
        if len(file_bytes) > _MAX_IMAGE_SIZE:
            raise HTTPException(status_code=400, detail="Размер файла превышает 20 МБ")

        ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
        filename = f"project_{project_id}_{int(time.time())}.{ext}"

        mb_result = await mb_upload(
            file_bytes=file_bytes,
            filename=filename,
            bucket=_IMAGE_BUCKET,
            content_type=content_type,
            generate_thumbnail=True,
            thumbnail_size=_PROJECT_IMAGE_THUMB_SIZE,
        )

        images = await self.repo._get_images(project_id)
        sort_order = max((img["sort_order"] for img in images), default=-1) + 1

        image = await self.repo.add_image(
            project_id=project_id,
            image_url=mb_result["public_url"],
            thumbnail_url=mb_result["variants"].get("thumbnail", mb_result["public_url"]),
            sort_order=sort_order,
        )

        await self._record_admin_write(
            ActivityAction.IMAGE_ADDED,
            project_id,
            existing.get("specialist_id"),
            {"image_id": image["id"]},
        )
        logger.info(f"admin_upload_image | project_id={project_id} image_id={image['id']}")
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])
        return image

    async def admin_attach_images(self, project_id: int, images: list[dict]) -> list[dict]:
        """
        Привязать к любому проекту фото, загруженные заранее
        (`admin_upload_image_file`). Порядок и лимит — как у специалиста.

        Выбрасывает ProjectNotFound, если проект не существует или удалён.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        added = await self._add_uploaded_images(project_id, images)
        image_ids = [image["id"] for image in added]
        # Одно событие на сохранение, как у специалиста.
        await self._record_admin_write(
            ActivityAction.IMAGE_ADDED,
            project_id,
            existing.get("specialist_id"),
            {"image_ids": image_ids},
        )
        logger.info(f"admin_attach_images | project_id={project_id} image_ids={image_ids}")
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])
        return added

    async def admin_delete_image(self, project_id: int, image_id: int) -> None:
        """
        Удалить изображение из любого проекта от имени администратора.

        Выбрасывает ProjectNotFound или ValidationError.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        image = await self.repo.get_image_by_id(image_id)
        if image is None or image["project_id"] != project_id:
            raise ValidationError(
                f"Изображение с ID {image_id} не найдено в проекте {project_id}"
            )

        deleted = await self.repo.delete_image(image_id)
        if not deleted:
            raise ValidationError(
                f"Изображение с ID {image_id} не найдено в проекте {project_id}"
            )
        # Файл — только если он больше ничей, как в delete_image_from_my_project:
        # именно админское удаление дублей и оставило проект 283 без трёх фото.
        schedule_release(self.repo.pool, image.get("image_url"), image.get("thumbnail_url"))

        await self._record_admin_write(
            ActivityAction.IMAGE_REMOVED,
            project_id,
            existing.get("specialist_id"),
            {"image_id": image_id},
        )
        logger.info(
            f"admin_delete_image | project_id={project_id} image_id={image_id}"
        )
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])

    async def admin_rotate_image(
        self, project_id: int, image_id: int, degrees: int
    ) -> dict:
        """Повернуть фото в любом проекте (админ)."""
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        image = await self.repo.get_image_by_id(image_id)
        if image is None or image["project_id"] != project_id:
            raise ValidationError(
                f"Изображение с ID {image_id} не найдено в проекте {project_id}"
            )

        result = await self._rotate_image_file(
            project_id, image, degrees, [existing.get("specialist_id")]
        )
        await self._record_admin_write(
            ActivityAction.UPDATED,
            project_id,
            existing.get("specialist_id"),
            {"image_id": image_id, "rotated": degrees},
        )
        return result

    async def admin_reorder_images(self, project_id: int, items: list[dict]) -> list[dict]:
        """
        Переупорядочить изображения любого проекта от имени администратора.

        Выбрасывает ProjectNotFound, если проект не существует или удалён.
        """
        existing = await self.repo.get_by_id_raw(project_id)
        if existing is None:
            raise ProjectNotFound(f"Проект с ID {project_id} не найден")

        result = await self.repo.update_images_order(project_id, items)
        await self._record_admin_write(
            ActivityAction.REORDERED,
            project_id,
            existing.get("specialist_id"),
            {"images": len(items)},
        )
        logger.info(f"admin_reorder_images | project_id={project_id} count={len(items)}")
        self._schedule_typesense_project_sync(project_id, [existing.get("specialist_id")])
        return result

    # -------------------------------------------------------------------------
    # Attribute types CRUD (admin only)
    # -------------------------------------------------------------------------

    async def list_attribute_types(self) -> list[dict]:
        """Получить все типы атрибутов проектов, отсортированные по sort_order."""
        return await self.repo.list_attribute_types()

    async def create_attribute_type(self, name: str, sort_order: int) -> dict:
        """
        Создать тип атрибута.

        Выбрасывает AttributeTypeAlreadyExists, если имя уже занято.
        """
        existing = await self.repo.get_attribute_type_by_name(name)
        if existing is not None:
            raise AttributeTypeAlreadyExists(
                f"Тип атрибута с названием '{name}' уже существует"
            )
        result = await self.repo.create_attribute_type(name, sort_order)
        logger.info(
            f"create_attribute_type | id={result['id']} name={name} sort_order={sort_order}"
        )
        return result

    async def update_attribute_type(self, type_id: int, data) -> dict:
        """
        Частично обновить тип атрибута.

        Выбрасывает AttributeTypeNotFound, если запись не найдена.
        Выбрасывает AttributeTypeAlreadyExists, если новое имя уже занято.
        Выбрасывает ValidationError, если не передано ни одного поля.
        """
        existing = await self.repo.get_attribute_type_by_id(type_id)
        if existing is None:
            raise AttributeTypeNotFound(f"Тип атрибута с ID {type_id} не найден")

        fields = {}
        if data.name is not None:
            if data.name != existing["name"]:
                name_conflict = await self.repo.get_attribute_type_by_name(data.name)
                if name_conflict is not None:
                    raise AttributeTypeAlreadyExists(
                        f"Тип атрибута с названием '{data.name}' уже существует"
                    )
            fields["name"] = data.name
        if data.sort_order is not None:
            fields["sort_order"] = data.sort_order

        if not fields:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        result = await self.repo.update_attribute_type(type_id, fields)
        if result is None:
            raise AttributeTypeNotFound(f"Тип атрибута с ID {type_id} не найден")

        logger.info(
            f"update_attribute_type | id={type_id} fields={list(fields.keys())}"
        )
        return result

    async def delete_attribute_type(self, type_id: int) -> None:
        """
        Физически удалить тип атрибута.

        Выбрасывает AttributeTypeNotFound, если запись не найдена.
        """
        deleted = await self.repo.delete_attribute_type(type_id)
        if not deleted:
            raise AttributeTypeNotFound(f"Тип атрибута с ID {type_id} не найден")
        logger.info(f"delete_attribute_type | id={type_id}")

    # -------------------------------------------------------------------------
    # Plan management — specialist self-service
    # -------------------------------------------------------------------------

    async def list_plans_my_project(
        self, user_id: int, project_id: int
    ) -> list[dict]:
        """
        Получить список планировок проекта текущего специалиста.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])
        return await self.repo.get_plans(project_id)

    async def upload_plan_to_my_project(
        self, user_id: int, project_id: int, file: UploadFile
    ) -> dict:
        """
        Загрузить планировку/чертёж в проект текущего специалиста.
        Изображения (JPEG/PNG/WebP) получают thumbnail, PDF — нет.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        content_type = file.content_type or "application/octet-stream"
        if content_type not in _PLAN_ALLOWED_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP, PDF",
            )

        file_bytes = await file.read()
        if len(file_bytes) > _MAX_PLAN_SIZE:
            raise HTTPException(status_code=400, detail="Размер файла превышает 50 МБ")

        is_image = content_type in _PLAN_IMAGE_TYPES
        ext = (file.filename or "file").rsplit(".", 1)[-1].lower()
        filename = f"plan_{project_id}_{int(time.time())}.{ext}"

        mb_result = await mb_upload(
            file_bytes=file_bytes,
            filename=filename,
            bucket=_PLAN_BUCKET,
            content_type=content_type,
            generate_thumbnail=is_image,
        )

        existing = await self.repo.get_plans(project_id)
        sort_order = max((p["sort_order"] for p in existing), default=-1) + 1

        thumbnail_url = None
        if is_image:
            thumbnail_url = mb_result["variants"].get("thumbnail", mb_result["public_url"])

        plan = await self.repo.add_plan(
            project_id=project_id,
            file_url=mb_result["public_url"],
            thumbnail_url=thumbnail_url,
            file_name=file.filename or filename,
            content_type=content_type,
            sort_order=sort_order,
        )
        await self.repo.mark_manual_edit(project_id)
        # Планировки не входят в документ Typesense, поэтому индекс не трогаем,
        # но они стоят 5 баллов заполненности — балл пересчитать обязаны.
        schedule(recompute_project_quality(self.repo.pool, project_id))

        logger.info(
            f"upload_plan_to_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} plan_id={plan['id']} content_type={content_type}"
        )
        return plan

    async def upload_plan_file(self, user_id: int, file: UploadFile) -> dict:
        """
        Загрузить планировку, ещё не привязывая её к проекту, — как фото в
        `upload_image_file`: в БД ничего, брошенный файл подбирает
        scripts/cleanup_orphan_s3.py. Изображение получает превью, PDF — нет.
        Привязка — `attach_plans_to_my_project` при сохранении.
        Выбрасывает SpecialistNotFound.
        """
        specialist = await self._resolve_specialist(user_id)

        content_type = file.content_type or "application/octet-stream"
        if content_type not in _PLAN_ALLOWED_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP, PDF",
            )

        is_image = content_type in _PLAN_IMAGE_TYPES
        original_name = file.filename or ""
        ext = (original_name or "file").rsplit(".", 1)[-1].lower()
        filename = f"plan_specialist_{specialist['id']}_{int(time.time())}.{ext}"
        mb_result = await mb_upload_stream(
            file=file,
            filename=filename,
            bucket=_PLAN_BUCKET,
            content_type=content_type,
            max_size=_MAX_PLAN_SIZE,
            generate_thumbnail=is_image,
        )
        file_url = mb_result["public_url"]
        return {
            "file_url": file_url,
            "thumbnail_url": mb_result["variants"].get("thumbnail", file_url) if is_image else None,
            # Имя показывается на карточке PDF; длиннее 255 привязка его не примет.
            "file_name": (original_name or filename)[:255],
            "content_type": content_type,
        }

    async def attach_plans_to_my_project(
        self, user_id: int, project_id: int, plans: list[dict]
    ) -> list[dict]:
        """
        Привязать к проекту планировки, загруженные заранее (`upload_plan_file`).

        Встают в конец, в переданном порядке; всё или ничего, до
        MAX_PROJECT_PLANS на проект. Возвращает созданные записи с `id` — по
        ним редактор потом выставляет порядок.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])
        check_own_plans(plans, _PLAN_BUCKET)
        # Как у фото: файл мог быть освобождён чужим удалением между загрузкой
        # и сохранением.
        if await missing_files(plan["file_url"] for plan in plans):
            raise HTTPException(status_code=422, detail="Файл нужно загрузить заново: он не найден")

        added = await self.repo.add_plans_with_limit(project_id, plans, MAX_PROJECT_PLANS)
        if added is None:
            raise HTTPException(status_code=400, detail=_PLAN_LIMIT_DETAIL)
        await self.repo.mark_manual_edit(project_id)
        # Планировки не входят в документ Typesense, поэтому индекс не трогаем,
        # но они стоят 5 баллов заполненности — балл пересчитать обязаны.
        schedule(recompute_project_quality(self.repo.pool, project_id))

        logger.info(
            f"attach_plans_to_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} plan_ids={[plan['id'] for plan in added]}"
        )
        return added

    async def delete_plan_from_my_project(
        self, user_id: int, project_id: int, plan_id: int
    ) -> None:
        """
        Удалить планировку из проекта текущего специалиста.

        Файл уходит из бакета, только если он больше ничей, — как у фото в
        delete_image_from_my_project.
        Выбрасывает SpecialistNotFound, ProjectNotFound, ForbiddenError или ValidationError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        plan = await self.repo.get_plan_by_id(plan_id)
        if plan is None or plan["project_id"] != project_id:
            raise ValidationError(
                f"Планировка с ID {plan_id} не найдена в проекте {project_id}"
            )

        deleted = await self.repo.delete_plan(plan_id)
        if not deleted:
            raise ValidationError(
                f"Планировка с ID {plan_id} не найдена в проекте {project_id}"
            )
        schedule_release(self.repo.pool, plan.get("file_url"), plan.get("thumbnail_url"))
        await self.repo.mark_manual_edit(project_id)
        # Планировки не входят в документ Typesense, поэтому индекс не трогаем,
        # но они стоят 5 баллов заполненности — балл пересчитать обязаны.
        schedule(recompute_project_quality(self.repo.pool, project_id))

        logger.info(
            f"delete_plan_from_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} plan_id={plan_id}"
        )

    async def reorder_plans_my_project(
        self, user_id: int, project_id: int, items: list[dict]
    ) -> list[dict]:
        """
        Переупорядочить планировки проекта текущего специалиста.
        items — список {"id": int, "sort_order": int}.
        Выбрасывает SpecialistNotFound, ProjectNotFound или ForbiddenError.
        """
        specialist = await self._resolve_specialist(user_id)
        project_raw = await self._get_project_for_write(project_id)
        await self._check_ownership(project_raw, specialist["id"])

        result = await self.repo.update_plans_order(project_id, items)
        await self.repo.mark_manual_edit(project_id)
        # Планировки не входят в документ Typesense, поэтому индекс не трогаем,
        # но они стоят 5 баллов заполненности — балл пересчитать обязаны.
        schedule(recompute_project_quality(self.repo.pool, project_id))
        logger.info(
            f"reorder_plans_my_project | specialist_id={specialist['id']} "
            f"project_id={project_id} count={len(items)}"
        )
        return result
