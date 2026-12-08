from datetime import UTC, datetime

from fastapi import HTTPException, UploadFile

import app.typesense.sync as ts_sync
from app.clients.s3 import delete_file, upload_image, upload_image_stream
from app.exceptions import (
    ForbiddenError,
    SegmentNotFound,
    SpecialistContactNotFound,
    SpecialistNotFound,
    SpecializationAlreadyExists,
    SpecializationNotFound,
    ValidationError,
)
from app.models.activity import ActivityAction, ActivityEntity
from app.models.specialists import (
    SEARCH_INDEXING_CONSENT_TEXT,
    SEARCH_INDEXING_CONSENT_VERSION,
    AvailabilityUpdate,
    ContactsBatchCreate,
    SearchIndexingUpdate,
    SegmentCreate,
    SegmentReorderItem,
    SegmentUpdate,
    SpecialistCreate,
    SpecialistSelfCreate,
    SpecialistSelfUpdate,
    SpecialistUpdate,
    SpecializationCreate,
    SpecializationUpdate,
)
from app.repositories.master_works import MasterWorksRepository
from app.repositories.specialists import SpecialistRepository
from app.services.activity import record_user_activity
from app.services.file_release import missing_files
from app.services.master_works import group_works
from app.utils.activity_diff import build_changes
from app.utils.availability import effective_availability
from app.utils.inet import inet_or_none as _valid_ip
from app.utils.logging import get_logger
from app.utils.short_code import build_share_url
from app.utils.slug import generate_unique_slug
from app.utils.uploaded_images import check_own_file

logger = get_logger("services.specialists")

_MASTER = "master"


def availability_view(specialist: dict, *, private: bool) -> dict | None:
    """Занятость для ответа API — та же формула, что пишет документ в индекс.

    У эксперта `None`: колонки у него есть, но не читаются. `private` — сам
    мастер и админ: им видно, когда статус подтверждён и до какого дня это
    действует; клиенту — только состояние и дата освобождения.
    """
    if specialist.get("role") != _MASTER:
        return None
    availability = effective_availability(
        specialist.get("availability_status"),
        specialist.get("busy_until"),
        specialist.get("availability_confirmed_at"),
    )
    return {
        "state": availability.state,
        "status": availability.status,
        "busy_until": availability.busy_until,
        "confirmed_at": availability.confirmed_at if private else None,
        "confirm_by": availability.confirm_by if private else None,
    }


def _with_availability(specialist: dict | None, *, private: bool) -> dict | None:
    if specialist is not None:
        specialist["availability"] = availability_view(specialist, private=private)
    return specialist


class SpecialistService:
    def __init__(self, repo: SpecialistRepository):
        self.repo = repo

    def _resync_video_author(self, specialist_id: int) -> None:
        """Обновить подпись специалиста в его роликах.

        Имя и аватар лежат в документе video_posts (детальной ручки у видео
        нет, карточку рисует индекс), поэтому правка профиля обязана дойти до
        коллекции — иначе ролики останутся подписаны старым именем.
        Вызывается из всех точек, меняющих full_name или аватар.
        """
        ts_sync.schedule(
            ts_sync.resync_author_video_posts(self.repo.pool, "specialist", specialist_id),
            name=f"resync_author_video_posts:specialist:{specialist_id}",
        )

    # --- Read operations (public) ---

    async def list_specialists(
        self,
        page: int = 1,
        page_size: int = 20,
        role: str | None = None,
        specialization_id: int | None = None,
        city_id: int | None = None,
    ) -> dict:
        """
        Постраничный список активных специалистов.

        Возвращает словарь с полями items, total, page, page_size.
        """
        offset = (page - 1) * page_size

        items, total = await self.repo.list_specialists(
            role=role,
            specialization_id=specialization_id,
            city_id=city_id,
            limit=page_size,
            offset=offset,
        )

        logger.debug(
            f"list_specialists | page={page} page_size={page_size} "
            f"role={role} specialization_id={specialization_id} city_id={city_id} total={total}"
        )

        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def get_specialist_by_id(
        self,
        specialist_id: int,
        include_login: bool = False,
        public_only: bool = False,
    ) -> dict | None:
        """
        Получить полную карточку специалиста со специализациями.

        include_login=True добавляет логин связанного пользователя (только для админа).
        public_only=True открывает только опубликованный профиль действующего
        аккаунта. Для кабинета владельца есть GET /specialists/me.

        Возвращает None, если специалист не найден или удалён.
        """
        specialist = await self.repo.get_by_id(specialist_id, include_login=include_login)
        if public_only and specialist is not None and (
            specialist.get("owner_deleted_at") or not specialist.get("is_published")
        ):
            return None
        if specialist is not None:
            specialist["share_url"] = build_share_url("specialist", specialist["id"])
        await self._attach_works(specialist)
        await self._attach_videos(specialist)
        return _with_availability(specialist, private=include_login)

    async def _attach_videos(self, specialist: dict | None) -> None:
        """Опубликованные ролики в карточке — те же, что видит клиент в ленте."""
        if specialist is None:
            return
        videos = await self.repo.get_published_videos(specialist["id"])
        specialist["videos"] = [
            {**video, "share_url": build_share_url("video", video["id"])} for video in videos
        ]

    async def _attach_works(self, specialist: dict | None) -> None:
        """Прайс мастера в карточке — тем же видом, что получит клиент.

        Без пустых групп и без типичных цен: это публичная карточка, а форму
        кабинета кормит GET /specialists/me/works. У эксперта работ нет, и
        запрос за ними не делается.
        """
        if specialist is None or specialist.get("role") != _MASTER:
            return
        works = MasterWorksRepository(self.repo.pool)
        specialist["works"] = group_works(
            await works.list_specializations(specialist["id"]),
            await works.list_specialist_works(specialist["id"]),
            private=False,
        )

    async def list_specializations(self, role: str | None = None) -> list[dict]:
        """
        Получить справочник специализаций.

        Опциональная фильтрация по role. Без пагинации — справочник небольшой.
        """
        return await self.repo.list_specializations(role=role)

    # --- Specialist write operations (admin) ---

    async def create_specialist(self, data: SpecialistCreate) -> dict:
        """
        Создать нового специалиста.

        Возвращает полную карточку созданного специалиста.
        """
        if data.user_id is not None:
            user_type = await self.repo.get_user_type(data.user_id)
            if user_type is None:
                raise ValidationError(f"Пользователь с ID {data.user_id} не найден")
            if user_type == "admin":
                raise ValidationError("Администратор не может быть привязан к профилю специалиста")

        payload = {k: v for k, v in data.model_dump().items() if v is not None}
        # experience_years defaults to 0 — preserve it even when falsy
        if "experience_years" not in payload:
            payload["experience_years"] = data.experience_years

        specialist = await self.repo.create_specialist(payload)
        logger.info(f"create_specialist | id={specialist['id']} full_name={specialist['full_name']}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.CREATED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist["id"],
            specialist_id=specialist["id"],
            metadata={"role": payload.get("role"), "user_id": payload.get("user_id")},
        )
        return specialist

    async def update_specialist(self, specialist_id: int, data: SpecialistUpdate) -> dict:
        """
        Частично обновить специалиста.

        Обновляются только переданные поля. Явно переданный null удаляет значение
        для nullable-полей (call_time_from, call_time_to и др.).
        Выбрасывает SpecialistNotFound, если специалист не существует или удалён.
        Выбрасывает ValidationError, если не передано ни одного поля для обновления.
        """
        _NULLABLE = {'call_time_from', 'call_time_to', 'phone_number', 'email', 'about',
                     'avatar', 'user_id', 'company_id'}
        sent = data.model_dump(exclude_unset=True)
        fields = {k: v for k, v in sent.items() if v is not None or k in _NULLABLE}

        if not fields:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        if "user_id" in fields:
            user_type = await self.repo.get_user_type(fields["user_id"])
            if user_type is None:
                raise ValidationError(f"Пользователь с ID {fields['user_id']} не найден")
            if user_type == "admin":
                raise ValidationError("Администратор не может быть привязан к профилю специалиста")

        # Снимок «до» — для журнала и для сравнения роли ниже: без него в истории
        # специалиста не видно, кто снял его с публикации и что было до того.
        current = await self.repo.get_by_id(specialist_id)
        if current is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        if "role" in fields:
            new_role = fields["role"].value
            if current["role"] != new_role:
                fields["priority_rank"] = None

        result = await self.repo.update_specialist(specialist_id, fields)
        if result is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")
        logger.info(f"update_specialist | id={specialist_id} fields={list(fields.keys())}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))
        # Ресинк проектов если изменились поля, влияющие на видимость проектов
        if {"is_verified", "is_published", "is_active", "role"} & fields.keys():
            ts_sync.schedule(ts_sync.resync_specialist_projects(self.repo.pool, specialist_id))
            ts_sync.schedule(ts_sync.resync_specialist_articles(self.repo.pool, specialist_id))
        # Подпись автора в его роликах денормализована в документ video_posts.
        if {"full_name", "avatar", "avatar_thumbnail"} & fields.keys():
            self._resync_video_author(specialist_id)
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist_id,
            specialist_id=specialist_id,
            metadata=build_changes(
                fields, entity=ActivityEntity.SPECIALIST, before=dict(current)
            ),
        )
        return _with_availability(result, private=True)

    async def delete_specialist(self, specialist_id: int) -> None:
        """
        Мягкое удаление специалиста (deleted_at = NOW()).

        Выбрасывает SpecialistNotFound, если специалист не существует или уже удалён.
        """
        deleted = await self.repo.soft_delete_specialist(specialist_id)
        if not deleted:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")
        logger.info(f"delete_specialist | id={specialist_id}")
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist_id,
            specialist_id=specialist_id,
        )
        ts_sync.schedule(ts_sync.delete_specialist(specialist_id, self.repo.pool))

    # --- Specialist-specialization link operations (admin) ---

    async def add_specialization(self, specialist_id: int, specialization_id: int) -> None:
        """
        Привязать специализацию к специалисту.

        Выбрасывает SpecialistNotFound, если специалист не существует.
        Выбрасывает SpecializationAlreadyExists, если связь уже есть.
        """
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        count = await self.repo.count_specializations(specialist_id)
        if count >= 3:
            raise ValidationError("Нельзя добавить более 3 специализаций")

        created = await self.repo.add_specialization_to_specialist(specialist_id, specialization_id)
        if not created:
            raise SpecializationAlreadyExists(
                f"Специализация {specialization_id} уже привязана к специалисту {specialist_id}"
            )
        logger.info(f"add_specialization | specialist_id={specialist_id} specialization_id={specialization_id}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))

    async def remove_specialization(self, specialist_id: int, specialization_id: int) -> None:
        """
        Отвязать специализацию от специалиста.

        Выбрасывает SpecialistNotFound или SpecializationNotFound,
        если специалист либо связь не найдены.
        """
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        removed = await self.repo.remove_specialization_from_specialist(specialist_id, specialization_id)
        if not removed:
            raise SpecializationNotFound(
                f"Специализация {specialization_id} не привязана к специалисту {specialist_id}"
            )
        logger.info(f"remove_specialization | specialist_id={specialist_id} specialization_id={specialization_id}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))

    # --- Specialization CRUD (admin) ---

    async def create_specialization(self, data: SpecializationCreate) -> dict:
        """
        Создать новую специализацию.

        Возвращает созданную специализацию.
        """
        specialization = await self.repo.create_specialization(
            name=data.name,
            role=data.role.value,
            description=data.description,
        )
        logger.info(f"create_specialization | id={specialization['id']} name={data.name}")
        return specialization

    async def update_specialization(self, specialization_id: int, data: SpecializationUpdate) -> dict:
        """
        Частично обновить специализацию.

        Выбрасывает SpecializationNotFound, если запись не найдена.
        """
        existing = await self.repo.get_specialization_by_id(specialization_id)
        if existing is None:
            raise SpecializationNotFound(f"Специализация с ID {specialization_id} не найдена")

        fields: dict = {}

        if data.name is not None:
            fields["name"] = data.name

        if data.role is not None:
            fields["role"] = data.role.value

        if data.description is not None:
            fields["description"] = data.description

        result = await self.repo.update_specialization(specialization_id, fields)
        if result is None:
            raise SpecializationNotFound(f"Специализация с ID {specialization_id} не найдена")

        logger.info(f"update_specialization | id={specialization_id} fields={list(fields.keys())}")
        return result

    async def delete_specialization(self, specialization_id: int) -> None:
        """
        Физически удалить специализацию.

        Выбрасывает SpecializationNotFound, если запись не найдена.
        """
        deleted = await self.repo.delete_specialization(specialization_id)
        if not deleted:
            raise SpecializationNotFound(f"Специализация с ID {specialization_id} не найдена")
        logger.info(f"delete_specialization | id={specialization_id}")

    # --- Segments CRUD (admin) ---

    async def list_segments(self) -> list[dict]:
        """Получить справочник сегментов (премиум/бизнес/стандарт и т.п.)."""
        return await self.repo.list_segments()

    async def create_segment(self, data: SegmentCreate) -> dict:
        """Создать новый сегмент. Slug генерируется из name."""
        slug = await generate_unique_slug(self.repo.pool, "segments", data.name)
        segment = await self.repo.create_segment(
            slug=slug,
            name=data.name,
            sort_order=data.sort_order,
        )
        logger.info(f"create_segment | id={segment['id']} name={data.name}")
        return segment

    async def update_segment(self, segment_id: int, data: SegmentUpdate) -> dict:
        """Переименовать сегмент и автоматически обновить его уникальный slug."""
        existing = await self.repo.get_segment_by_id(segment_id)
        if existing is None:
            raise SegmentNotFound(f"Сегмент с ID {segment_id} не найден")

        if data.name == existing["name"]:
            return existing

        slug = await generate_unique_slug(
            self.repo.pool,
            "segments",
            data.name,
            exclude_id=segment_id,
        )
        affected_specialist_ids = await self.repo.get_specialist_ids_by_segment(segment_id)
        segment = await self.repo.update_segment(segment_id, slug=slug, name=data.name)
        if segment is None:
            raise SegmentNotFound(f"Сегмент с ID {segment_id} не найден")

        logger.info(
            f"update_segment | id={segment_id} name={data.name} "
            f"affected_specialists={len(affected_specialist_ids)}"
        )
        if affected_specialist_ids:
            ts_sync.schedule(
                ts_sync.fetch_and_upsert_specialists(
                    self.repo.pool,
                    affected_specialist_ids,
                )
            )
        return segment

    async def reorder_segments(self, items: list[SegmentReorderItem]) -> None:
        """Update several segment sort_order values in one transaction."""
        await self.repo.reorder_segments(
            [{"id": item.id, "sort_order": item.sort_order} for item in items]
        )

    async def delete_segment(self, segment_id: int) -> None:
        """
        Удалить сегмент.

        Каскадно отвязывается от всех специалистов — их документы точечно
        ресинкаются в Typesense, иначе сегмент останется в индексе до reindex.
        """
        affected_specialist_ids = await self.repo.get_specialist_ids_by_segment(segment_id)
        deleted = await self.repo.delete_segment(segment_id)
        if not deleted:
            raise SegmentNotFound(f"Сегмент с ID {segment_id} не найден")
        logger.info(f"delete_segment | id={segment_id} affected_specialists={len(affected_specialist_ids)}")
        for specialist_id in affected_specialist_ids:
            ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))

        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.SPECIALIST,
            metadata={"segment_id": segment_id, "affected": len(affected_specialist_ids)},
        )

    # --- Segments (admin + self) ---

    async def set_segments(self, specialist_id: int, segment_ids: list[int]) -> list[dict]:
        """
        Установить/обновить список сегментов специалиста (admin).

        Выбрасывает SpecialistNotFound, если специалист не найден.
        """
        if not await self.repo.exists(specialist_id):
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        await self.repo.set_segments(specialist_id, segment_ids)
        logger.info(f"set_segments | specialist_id={specialist_id} segment_ids={segment_ids}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))
        return await self.repo.get_segments(specialist_id)

    async def set_my_segments(self, user_id: int, segment_ids: list[int]) -> list[dict]:
        """Установить сегменты для текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        await self.repo.set_segments(specialist["id"], segment_ids)
        logger.info(f"set_segments | specialist_id={specialist['id']} segment_ids={segment_ids}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        return await self.repo.get_segments(specialist["id"])

    # --- Priority rank (admin) ---

    async def set_priority(self, role: str, ids: list[int]) -> None:
        """
        Задать кураторский порядок выдачи для одной роли специалистов.

        Порядок id в списке = порядок выдачи. Ранги другой роли не меняются.
        """
        seen: set[int] = set()
        duplicate_ids: set[int] = set()
        for specialist_id in ids:
            if specialist_id in seen:
                duplicate_ids.add(specialist_id)
            seen.add(specialist_id)
        if duplicate_ids:
            duplicates = ", ".join(map(str, sorted(duplicate_ids)))
            raise ValidationError(f"Список содержит повторяющиеся ID: {duplicates}")

        result = await self.repo.set_priority_ranks(role, ids)
        errors = []
        if result.missing_ids:
            errors.append(
                "Специалисты с ID "
                f"{', '.join(map(str, result.missing_ids))} не найдены"
            )
        if result.wrong_role_ids:
            errors.append(
                "Специалисты с ID "
                f"{', '.join(map(str, result.wrong_role_ids))} "
                f"не относятся к роли {role}"
            )
        if errors:
            raise ValidationError("; ".join(errors))

        logger.info(
            "set_priority | "
            f"role={role} count={len(ids)} affected={len(result.affected_ids)}"
        )
        # Одно событие на расстановку: это один кураторский жест, и роль в нём
        # важнее списка — ранги другой роли остались как были.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.REORDERED,
            entity_type=ActivityEntity.SPECIALIST,
            metadata={
                "role": role,
                "ids": ids[:50],
                "count": len(ids),
                "affected": len(result.affected_ids),
            },
        )
        if result.affected_ids:
            ts_sync.schedule(
                ts_sync.fetch_and_upsert_specialists(
                    self.repo.pool,
                    result.affected_ids,
                )
            )

    # --- Self-service (authenticated specialist) ---

    async def create_my_profile(self, user_id: int, data: SpecialistSelfCreate) -> dict:
        """Заполнить профиль специалиста при онбординге. Запись уже существует после регистрации."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise ValidationError("Профиль специалиста не найден. Обратитесь к администратору.")

        fields = {k: v for k, v in data.model_dump().items() if v is not None}
        # experience_years=0 — falsy, нужно сохранить явно
        fields["experience_years"] = data.experience_years
        result = await self.repo.update_specialist(specialist["id"], fields)
        if result is None:
            raise ValidationError("Не удалось обновить профиль специалиста")

        logger.info(f"create_my_profile (onboarding) | specialist_id={specialist['id']} user_id={user_id}")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist["id"],
            specialist_id=specialist["id"],
            metadata=build_changes(
                fields, entity=ActivityEntity.SPECIALIST, extra={"onboarding": True}
            ),
        )
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        ts_sync.schedule(ts_sync.resync_specialist_projects(self.repo.pool, specialist["id"]))
        ts_sync.schedule(ts_sync.resync_specialist_articles(self.repo.pool, specialist["id"]))
        return _with_availability(result, private=True)

    async def get_my_profile(self, user_id: int) -> dict:
        """Получить полный профиль текущего специалиста по user_id."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        profile = await self.repo.get_by_id(specialist["id"])
        await self._attach_works(profile)
        return _with_availability(profile, private=True)

    async def set_my_availability(self, user_id: int, data: AvailabilityUpdate) -> dict:
        """Записать статус занятости мастера. Повтор того же статуса — подтверждение.

        Только мастер: у эксперта занятости нет, и молча принять запрос значило
        бы завести статус, который нигде не показывается.
        """
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        if specialist.get("role") != _MASTER:
            raise ForbiddenError("Занятость указывают только мастера")

        saved = await self.repo.set_availability(
            specialist["id"], data.status.value, data.busy_until
        )
        if saved is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))

        # Подтверждение без изменения в журнал не идёт: это одна и та же строка
        # раз в две недели на каждого мастера, и за ней не видно настоящих правок.
        changed = {
            key: saved[key]
            for key in ("availability_status", "busy_until")
            if saved[key] != specialist.get(key)
        }
        logger.info(
            f"set_my_availability | specialist_id={specialist['id']} "
            f"status={saved['availability_status']} changed={sorted(changed)}"
        )
        if changed:
            await record_user_activity(
                self.repo.pool,
                actor_user_id=user_id,
                action=ActivityAction.UPDATED,
                entity_type=ActivityEntity.SPECIALIST,
                entity_id=specialist["id"],
                specialist_id=specialist["id"],
                metadata=build_changes(
                    changed, entity=ActivityEntity.SPECIALIST, before=dict(specialist)
                ),
            )
        return availability_view({"role": _MASTER, **saved}, private=True)

    async def get_my_search_indexing(self, user_id: int) -> dict:
        """Состояние согласия на показ в поисковиках и текст для кабинета."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        return _search_indexing_view(specialist.get("search_indexing_at"))

    async def set_my_search_indexing(
        self,
        user_id: int,
        data: SearchIndexingUpdate,
        *,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> dict:
        """Дать или отозвать согласие на показ профиля в поисковиках.

        Согласие действительно только на текст, который человек видел, поэтому
        версия из запроса должна совпасть с текущей. Отзыв принимается при любой
        версии: отозвать согласие можно всегда.
        """
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        if data.enabled and data.consent_version != SEARCH_INDEXING_CONSENT_VERSION:
            raise ValidationError("Текст согласия обновился. Обновите страницу и прочитайте его ещё раз")

        before = specialist.get("search_indexing_at") is not None
        since = await self.repo.set_search_indexing(
            specialist["id"],
            granted=data.enabled,
            consent_version=data.consent_version if data.enabled else SEARCH_INDEXING_CONSENT_VERSION,
            actor_user_id=user_id,
            ip=_valid_ip(ip),
            user_agent=(user_agent or None) and user_agent[:500],
        )
        logger.info(
            f"set_my_search_indexing | specialist_id={specialist['id']} enabled={data.enabled}"
        )
        if before != data.enabled:
            await record_user_activity(
                self.repo.pool,
                actor_user_id=user_id,
                action=ActivityAction.UPDATED,
                entity_type=ActivityEntity.SPECIALIST,
                entity_id=specialist["id"],
                specialist_id=specialist["id"],
                metadata={"changes": {"search_indexing": [before, data.enabled]}},
            )
        return _search_indexing_view(since)

    async def update_my_profile(self, user_id: int, data: SpecialistSelfUpdate) -> dict:
        """Частично обновить собственный профиль специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")

        _NULLABLE = {
            'call_time_from', 'call_time_to', 'phone_number', 'email', 'about',
            'min_order_rub', 'pricing_note',
        }
        sent = data.model_dump(exclude_unset=True)
        consent_version = sent.pop("publication_consent_version", None)
        if specialist.get("role") != _MASTER:
            # Условия прайса есть только у мастера: у эксперта этих полей нет
            # ни в форме, ни на карточке, и записанное значение нигде бы не всплыло.
            sent.pop("min_order_rub", None)
            sent.pop("pricing_note", None)
        fields = {k: v for k, v in sent.items() if v is not None or k in _NULLABLE}
        if not fields:
            raise ValidationError("Нужно передать хотя бы одно поле для обновления")

        if fields.get("is_published") is True:
            if consent_version is None:
                raise ValidationError("Подтвердите согласие на публикацию данных профиля")
            if not (fields.get("full_name", specialist["full_name"]) or "").strip():
                raise ValidationError("Укажите имя перед публикацией профиля")
            fields["publication_consent_version"] = consent_version
            fields["publication_consented_at"] = datetime.now(UTC)

        result = await self.repo.update_specialist(specialist["id"], fields)
        if result is None:
            raise SpecialistNotFound("Профиль специалиста не найден")
        logger.info(f"update_my_profile | specialist_id={specialist['id']} fields={list(fields.keys())}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        # Если изменился is_published — обновить видимость проектов в Typesense
        if "is_published" in fields:
            ts_sync.schedule(ts_sync.resync_specialist_projects(self.repo.pool, specialist["id"]))
            ts_sync.schedule(ts_sync.resync_specialist_articles(self.repo.pool, specialist["id"]))
        if {"full_name", "is_published"} & fields.keys():
            self._resync_video_author(specialist["id"])
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.UPDATED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist["id"],
            specialist_id=specialist["id"],
            metadata=build_changes(
                fields, entity=ActivityEntity.SPECIALIST, before=dict(specialist)
            ),
        )
        return _with_availability(result, private=True)

    async def replace_my_contacts(self, user_id: int, contacts: list[dict]) -> list[dict]:
        """Полностью заменить контакты текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        if len(contacts) > 3:
            raise ValidationError("Нельзя добавить более 3 способов связи")
        result = await self.repo.replace_contacts(specialist["id"], contacts)
        logger.info(f"replace_my_contacts | specialist_id={specialist['id']} count={len(result)}")
        return result

    async def add_my_contacts(self, user_id: int, contacts: list[dict]) -> list[dict]:
        """Добавить контакты текущему специалисту."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        current = await self.repo.count_contacts(specialist["id"])
        if current + len(contacts) > 3:
            raise ValidationError("Нельзя добавить более 3 способов связи")
        result = await self.repo.add_contacts(specialist["id"], contacts)
        logger.info(f"add_my_contacts | specialist_id={specialist['id']} count={len(result)}")
        return result

    async def add_my_specialization(self, user_id: int, specialization_id: int) -> None:
        """Привязать специализацию к собственному профилю специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")

        count = await self.repo.count_specializations(specialist["id"])
        if count >= 3:
            raise ValidationError("Нельзя добавить более 3 специализаций")

        created = await self.repo.add_specialization_to_specialist(specialist["id"], specialization_id)
        if not created:
            raise SpecializationAlreadyExists(f"Специализация {specialization_id} уже привязана")
        logger.info(f"add_my_specialization | specialist_id={specialist['id']} specialization_id={specialization_id}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))

    async def remove_my_specialization(self, user_id: int, specialization_id: int) -> None:
        """Отвязать специализацию от собственного профиля специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        removed = await self.repo.remove_specialization_from_specialist(specialist["id"], specialization_id)
        if not removed:
            raise SpecializationNotFound(f"Специализация {specialization_id} не привязана к вашему профилю")
        logger.info(
            f"remove_my_specialization | specialist_id={specialist['id']} "
            f"specialization_id={specialization_id}"
        )
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))

    # --- Contacts (admin + self) ---

    async def add_contacts(self, specialist_id: int, data: ContactsBatchCreate) -> list[dict]:
        """
        Пакетно добавить контакты специалисту.

        Выбрасывает SpecialistNotFound, если специалист не существует или удалён.
        Возвращает список добавленных контактов.
        """
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        contacts = [{"name": c.name, "value": c.value} for c in data.contacts]
        current = await self.repo.count_contacts(specialist_id)
        if current + len(contacts) > 3:
            raise ValidationError("Нельзя добавить более 3 способов связи")
        result = await self.repo.add_contacts(specialist_id, contacts)
        logger.info(f"add_contacts | specialist_id={specialist_id} count={len(result)}")
        return result

    async def replace_contacts(self, specialist_id: int, contacts: list[dict]) -> list[dict]:
        """Полностью заменить контакты специалиста (admin)."""
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")
        if len(contacts) > 3:
            raise ValidationError("Нельзя добавить более 3 способов связи")
        result = await self.repo.replace_contacts(specialist_id, contacts)
        logger.info(f"replace_contacts | specialist_id={specialist_id} count={len(result)}")
        return result

    async def get_my_contacts(self, user_id: int) -> list[dict]:
        """
        Получить контакты специалиста по user_id текущего пользователя.

        Выбрасывает SpecialistNotFound, если specialist-запись для данного user_id не найдена.
        """
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")

        return await self.repo.get_contacts_by_specialist_id(specialist["id"])

    async def get_contacts_by_specialist_id(self, specialist_id: int) -> list[dict]:
        """
        Получить все контакты специалиста по ID.

        Выбрасывает SpecialistNotFound, если специалист не существует или удалён.
        """
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        return await self.repo.get_contacts_by_specialist_id(specialist_id)

    async def delete_my_contact(self, user_id: int, contact_id: int) -> None:
        """Удалить свой контакт."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        deleted = await self.repo.delete_contact(contact_id, specialist["id"])
        if not deleted:
            raise SpecialistContactNotFound(f"Контакт с ID {contact_id} не найден")

    async def delete_contact(self, specialist_id: int, contact_id: int) -> None:
        """Удалить контакт специалиста (admin)."""
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")
        deleted = await self.repo.delete_contact(contact_id, specialist_id)
        if not deleted:
            raise SpecialistContactNotFound(f"Контакт с ID {contact_id} не найден")

    # --- Avatar ---

    _AVATAR_BUCKET = "specialists/avatars"
    _AVATAR_THUMB_BUCKET = "specialists/avatars/thumbnails"
    _ALLOWED_AVATAR_TYPES = {"image/png", "image/jpeg", "image/webp"}
    _MAX_AVATAR_SIZE = 5 * 1024 * 1024  # 5 MB

    async def _release_avatar(self, *urls: str | None) -> None:
        """Стереть прежний аватар и его превью, если они больше ни у кого не стоят.

        Правило то же, что у логотипа компании (CompanyService._release_logo):
        только после записи новой ссылки, только ничей файл, при любой ошибке
        файл остаётся. Превью аватара — отдельный файл, который грузит клиент,
        поэтому проверяется и уходит сам по себе.
        """
        for url in urls:
            if not url:
                continue
            try:
                if await self.repo.avatar_in_use(url):
                    continue
                await delete_file(url)
            except Exception as e:
                logger.warning(f"release_avatar | файл оставлен url={url} err={e}")

    async def _store_avatar(
        self,
        specialist_id: int,
        avatar_url: str,
        thumbnail_url: str | None,
        old_urls: tuple[str | None, str | None],
        *,
        actor_user_id: int | None = None,
    ) -> dict:
        """Записать новый портрет и сделать всё, что за этим следует.

        Прежние файлы освобождаются только после записи новой ссылки; карточка
        и подпись автора в роликах переиндексируются; в журнал — одно событие.
        Общее для старых ручек (файл в запросе) и привязки заранее загруженного.
        """
        await self.repo.update_avatar(specialist_id, avatar_url, thumbnail_url or None)
        await self._release_avatar(*old_urls)
        logger.info(f"store_avatar | specialist_id={specialist_id} url={avatar_url}")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=actor_user_id,
            action=ActivityAction.IMAGE_ADDED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist_id,
            specialist_id=specialist_id,
            metadata={"avatar": True},
        )
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))
        self._resync_video_author(specialist_id)
        return {"avatar_url": avatar_url, "thumbnail_url": thumbnail_url or None}

    async def _avatar_target(self, *, user_id: int | None = None, specialist_id: int | None = None) -> int:
        """Номер карточки: своей (по пользователю) или указанной (админ)."""
        if user_id is not None:
            specialist = await self.repo.get_by_user_id(user_id)
            if specialist is None:
                raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
            return specialist["id"]
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")
        return specialist_id

    async def upload_avatar_file(
        self,
        file: UploadFile,
        thumbnail: UploadFile | None = None,
        *,
        user_id: int | None = None,
        specialist_id: int | None = None,
    ) -> dict:
        """Положить портрет и кружок от обрезки в бакет, НЕ ставя их карточке.

        Форма грузит их сразу после обрезки, а ставит при сохранении
        (`attach_avatar`): «Отмена» не должна оставлять новый портрет на сайте.
        В БД здесь не пишется ничего — брошенный файл подбирает
        scripts/cleanup_orphan_s3.py. Кружок режет клиент, поэтому он едет
        вторым файлом, а не выводится из оригинала.
        """
        target = await self._avatar_target(user_id=user_id, specialist_id=specialist_id)

        content_type = file.content_type or "image/jpeg"
        if content_type not in self._ALLOWED_AVATAR_TYPES:
            raise ValidationError(f"Недопустимый тип файла: {content_type}")

        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "jpg"
        result = await upload_image_stream(
            file=file,
            filename=f"specialist_{target}_avatar.{ext}",
            bucket=self._AVATAR_BUCKET,
            content_type=content_type,
            max_size=self._MAX_AVATAR_SIZE,
        )
        thumbnail_url = None
        if thumbnail is not None:
            thumb_result = await upload_image_stream(
                file=thumbnail,
                filename=f"specialist_{target}_avatar_thumb.png",
                bucket=self._AVATAR_THUMB_BUCKET,
                content_type="image/png",
                max_size=self._MAX_AVATAR_SIZE,
            )
            thumbnail_url = thumb_result["public_url"]
        return {"avatar_url": result["public_url"], "thumbnail_url": thumbnail_url}

    async def attach_avatar(
        self,
        avatar_url: str,
        thumbnail_url: str | None,
        *,
        user_id: int | None = None,
        specialist_id: int | None = None,
    ) -> dict:
        """Поставить карточке портрет, загруженный заранее (`upload_avatar_file`).

        Адреса пишет клиент, поэтому проверяются: оригинал — из папки портретов,
        кружок — из папки кружков (у него свой хеш, «от того же оригинала» тут
        не проверить), и оба файла ещё лежат в бакете — между загрузкой и
        сохранением их могло освободить чужое удаление тех же байтов.
        """
        target = await self._avatar_target(user_id=user_id, specialist_id=specialist_id)
        check_own_file(avatar_url, self._AVATAR_BUCKET)
        if thumbnail_url:
            check_own_file(thumbnail_url, self._AVATAR_THUMB_BUCKET)
        if await missing_files([avatar_url, thumbnail_url]):
            raise HTTPException(status_code=422, detail="Фото нужно загрузить заново: файл не найден")
        old_urls = await self.repo.get_avatar_urls(target)
        return await self._store_avatar(target, avatar_url, thumbnail_url, old_urls, actor_user_id=user_id)

    async def upload_my_avatar(self, user_id: int, file: UploadFile, thumbnail: UploadFile | None = None) -> dict:
        """Загрузить или заменить аватар текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")

        content_type = file.content_type or "image/jpeg"
        if content_type not in self._ALLOWED_AVATAR_TYPES:
            raise ValidationError(f"Недопустимый тип файла: {content_type}")

        file_bytes = await file.read()
        if len(file_bytes) > self._MAX_AVATAR_SIZE:
            raise ValidationError("Размер файла превышает 5 МБ")

        old_urls = await self.repo.get_avatar_urls(specialist["id"])

        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "jpg"
        result = await upload_image(
            file_bytes=file_bytes,
            filename=f"specialist_{specialist['id']}_avatar.{ext}",
            bucket=self._AVATAR_BUCKET,
            content_type=content_type,
        )

        thumbnail_url = None
        if thumbnail is not None:
            thumb_bytes = await thumbnail.read()
            thumb_result = await upload_image(
                file_bytes=thumb_bytes,
                filename=f"specialist_{specialist['id']}_avatar_thumb.png",
                bucket=self._AVATAR_THUMB_BUCKET,
                content_type="image/png",
            )
            thumbnail_url = thumb_result["public_url"]

        return await self._store_avatar(
            specialist["id"], result["public_url"], thumbnail_url, old_urls, actor_user_id=user_id
        )

    async def delete_my_avatar(self, user_id: int) -> None:
        """Удалить аватар текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")

        old_urls = await self.repo.get_avatar_urls(specialist["id"])
        await self.repo.update_avatar(specialist["id"], None, None)
        await self._release_avatar(*old_urls)
        await self.repo.update_specialist(specialist["id"], {"is_published": False})
        logger.info(f"delete_my_avatar | specialist_id={specialist['id']}")
        await record_user_activity(
            self.repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.IMAGE_REMOVED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist["id"],
            specialist_id=specialist["id"],
            metadata={"avatar": True, "changes": {"is_published": [True, False]}},
        )
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        ts_sync.schedule(ts_sync.resync_specialist_projects(self.repo.pool, specialist["id"]))
        ts_sync.schedule(ts_sync.resync_specialist_articles(self.repo.pool, specialist["id"]))
        self._resync_video_author(specialist["id"])

    async def upload_avatar(self, specialist_id: int, file: UploadFile, thumbnail: UploadFile | None = None) -> dict:
        """Загрузить или заменить аватар специалиста (admin)."""
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        content_type = file.content_type or "image/jpeg"
        if content_type not in self._ALLOWED_AVATAR_TYPES:
            raise ValidationError(f"Недопустимый тип файла: {content_type}")

        file_bytes = await file.read()
        if len(file_bytes) > self._MAX_AVATAR_SIZE:
            raise ValidationError("Размер файла превышает 5 МБ")

        old_urls = await self.repo.get_avatar_urls(specialist_id)

        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "jpg"
        result = await upload_image(
            file_bytes=file_bytes,
            filename=f"specialist_{specialist_id}_avatar.{ext}",
            bucket=self._AVATAR_BUCKET,
            content_type=content_type,
        )

        thumbnail_url = None
        if thumbnail is not None:
            thumb_bytes = await thumbnail.read()
            thumb_result = await upload_image(
                file_bytes=thumb_bytes,
                filename=f"specialist_{specialist_id}_avatar_thumb.png",
                bucket=self._AVATAR_THUMB_BUCKET,
                content_type="image/png",
            )
            thumbnail_url = thumb_result["public_url"]

        return await self._store_avatar(specialist_id, result["public_url"], thumbnail_url, old_urls)

    async def delete_avatar(self, specialist_id: int) -> None:
        """Удалить аватар специалиста (admin)."""
        specialist = await self.repo.get_by_id(specialist_id)
        if specialist is None:
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        old_urls = await self.repo.get_avatar_urls(specialist_id)
        await self.repo.update_avatar(specialist_id, None, None)
        await self._release_avatar(*old_urls)
        await self.repo.update_specialist(specialist_id, {"is_published": False})
        logger.info(f"delete_avatar | specialist_id={specialist_id}")
        # Как и у компании, удаление аватара снимает профиль с публикации.
        await record_user_activity(
            self.repo.pool,
            action=ActivityAction.IMAGE_REMOVED,
            entity_type=ActivityEntity.SPECIALIST,
            entity_id=specialist_id,
            specialist_id=specialist_id,
            metadata={"avatar": True, "changes": {"is_published": [True, False]}},
        )
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))
        ts_sync.schedule(ts_sync.resync_specialist_projects(self.repo.pool, specialist_id))
        ts_sync.schedule(ts_sync.resync_specialist_articles(self.repo.pool, specialist_id))
        self._resync_video_author(specialist_id)

    # --- Cities ---

    async def set_cities(self, specialist_id: int, city_ids: list[int]) -> list[dict]:
        """
        Установить/обновить список городов специалиста.

        Выбрасывает SpecialistNotFound, если специалист не найден.
        """
        if not await self.repo.exists(specialist_id):
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        await self.repo.set_cities(specialist_id, city_ids)
        logger.info(f"set_cities | specialist_id={specialist_id} city_ids={city_ids}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist_id))
        return await self.repo.get_cities(specialist_id)

    async def get_cities(self, specialist_id: int) -> list[dict]:
        """
        Получить города специалиста.

        Выбрасывает SpecialistNotFound, если специалист не найден.
        """
        if not await self.repo.exists(specialist_id):
            raise SpecialistNotFound(f"Специалист с ID {specialist_id} не найден")

        return await self.repo.get_cities(specialist_id)

    async def set_my_cities(self, user_id: int, city_ids: list[int]) -> list[dict]:
        """Установить города для текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        # specialist уже найден — вызываем repo напрямую, минуя повторную проверку в set_cities
        await self.repo.set_cities(specialist["id"], city_ids)
        logger.info(f"set_cities | specialist_id={specialist['id']} city_ids={city_ids}")
        ts_sync.schedule(ts_sync.fetch_and_upsert_specialist(self.repo.pool, specialist["id"]))
        return await self.repo.get_cities(specialist["id"])

    async def get_my_cities(self, user_id: int) -> list[dict]:
        """Получить города текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if specialist is None:
            raise SpecialistNotFound("Запись специалиста для текущего пользователя не найдена")
        return await self.repo.get_cities(specialist["id"])

    # --- Education ---

    async def add_my_education(self, user_id: int, records: list[dict]) -> list[dict]:
        """Добавить записи об образовании текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if not specialist:
            raise SpecialistNotFound("Профиль специалиста не найден")
        return await self.repo.add_education(specialist["id"], records)

    async def replace_my_education(self, user_id: int, records: list[dict]) -> list[dict]:
        """Полностью заменить список образований текущего специалиста."""
        specialist = await self.repo.get_by_user_id(user_id)
        if not specialist:
            raise SpecialistNotFound("Профиль специалиста не найден")
        return await self.repo.replace_education(specialist["id"], records)

    async def add_education(self, specialist_id: int, records: list[dict]) -> list[dict]:
        """Добавить записи об образовании специалисту (admin)."""
        specialist = await self.repo.get_by_id(specialist_id)
        if not specialist:
            raise SpecialistNotFound("Специалист не найден")
        return await self.repo.add_education(specialist_id, records)

    async def replace_education(self, specialist_id: int, records: list[dict]) -> list[dict]:
        """Полностью заменить список образований специалиста (admin)."""
        specialist = await self.repo.get_by_id(specialist_id)
        if not specialist:
            raise SpecialistNotFound("Специалист не найден")
        return await self.repo.replace_education(specialist_id, records)


def _search_indexing_view(since) -> dict:
    return {
        "enabled": since is not None,
        "since": since,
        "consent_version": SEARCH_INDEXING_CONSENT_VERSION,
        "consent_text": SEARCH_INDEXING_CONSENT_TEXT,
    }
