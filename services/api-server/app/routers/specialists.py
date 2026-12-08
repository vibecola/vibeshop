from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel

from app.database import get_db_pool
from app.exceptions import (
    CityNotFound,
    ForbiddenError,
    SegmentNotFound,
    SpecialistContactNotFound,
    SpecialistNotFound,
    ValidationError,
)
from app.models.master_works import (
    WORK_NAME_MAX,
    MasterWorksReplace,
    MasterWorksResponse,
    MasterWorkSuggestion,
)
from app.models.specialists import (
    AvailabilityResponse,
    AvailabilityUpdate,
    AvatarFile,
    AvatarUploadResponse,
    CitiesSetRequest,
    CityResponse,
    ContactResponse,
    ContactsBatchCreate,
    ContactsReplace,
    EducationBatchCreate,
    EducationReplace,
    EducationResponse,
    PriorityRankSetRequest,
    SearchIndexingResponse,
    SearchIndexingUpdate,
    SegmentCreate,
    SegmentIdsSetRequest,
    SegmentReorderItem,
    SegmentResponse,
    SegmentUpdate,
    SpecialistCreate,
    SpecialistDetailResponse,
    SpecialistListResponse,
    SpecialistRole,
    SpecialistSelfCreate,
    SpecialistSelfUpdate,
    SpecialistUpdate,
)
from app.models.users import UserType
from app.repositories.master_works import MasterWorksRepository
from app.repositories.specialists import SpecialistRepository
from app.repositories.users import UserRepository
from app.services.master_works import MasterWorksService
from app.services.specialists import SpecialistService
from app.services.users import UserService
from app.utils import security
from app.utils.logging import get_logger
from app.utils.rate_limit import limiter
from app.utils.short_code import resolve_id

router = APIRouter(prefix="/specialists", tags=["Specialists"])
logger = get_logger("routers.specialists")


# --- Response Models ---

class OperationResult(BaseModel):
    """Результат успешной операции"""
    ok: bool


# --- Dependencies ---

def get_specialist_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> SpecialistRepository:
    return SpecialistRepository(pool)

def get_specialist_service(
    repo: SpecialistRepository = Depends(get_specialist_repository),
) -> SpecialistService:
    return SpecialistService(repo)

SpecialistServiceDep = Annotated[SpecialistService, Depends(get_specialist_service)]


def get_user_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> UserService:
    return UserService(UserRepository(pool))

UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_master_works_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> MasterWorksService:
    return MasterWorksService(MasterWorksRepository(pool), SpecialistRepository(pool))

MasterWorksServiceDep = Annotated[MasterWorksService, Depends(get_master_works_service)]


# --- Public read endpoints ---

@router.get("/", response_model=SpecialistListResponse)
async def list_specialists(
    service: SpecialistServiceDep,
    page: int = Query(1, ge=1, description="Номер страницы"),
    page_size: int = Query(20, ge=1, le=100, description="Размер страницы"),
    role: SpecialistRole | None = Query(None, description="Фильтр по роли (expert / master)"),
    specialization_id: int | None = Query(None, ge=1, description="Фильтр по ID специализации"),
    city_id: int | None = Query(None, ge=1, description="Фильтр по городу"),
):
    """Список активных специалистов с пагинацией (Публичный)"""
    return await service.list_specialists(
        page=page,
        page_size=page_size,
        role=role.value if role is not None else None,
        specialization_id=specialization_id,
        city_id=city_id,
    )


# --- Segments (reference data) + priority (must be before /{specialist_id}) ---

@router.get("/segments", response_model=list[SegmentResponse])
async def list_segments(service: SpecialistServiceDep):
    """Список сегментов специалистов (премиум/бизнес/стандарт и т.п.) (Публичный)"""
    return await service.list_segments()


@router.post("/segments", response_model=SegmentResponse, status_code=status.HTTP_201_CREATED)
async def create_segment(
    data: SegmentCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать сегмент специалистов (Только админ)"""
    try:
        security.check_admin(current_user, "управлять сегментами специалистов")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=create_segment")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    return await service.create_segment(data)


@router.patch("/segments/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_segments(
    items: list[SegmentReorderItem],
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Reorder specialist segments (admin only)."""
    try:
        security.check_admin(
            current_user,
            "\u0443\u043f\u0440\u0430\u0432\u043b\u044f\u0442\u044c "
            "\u043f\u043e\u0440\u044f\u0434\u043a\u043e\u043c "
            "\u0441\u0435\u0433\u043c\u0435\u043d\u0442\u043e\u0432 "
            "\u0441\u043f\u0435\u0446\u0438\u0430\u043b\u0438\u0441\u0442\u043e\u0432",
        )
    except ForbiddenError as e:
        logger.warning(
            "Unauthorized admin action attempt | "
            f"user_id={current_user['id']} action=reorder_segments"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    await service.reorder_segments(items)


@router.patch("/segments/{segment_id}", response_model=SegmentResponse)
async def update_segment(
    segment_id: int,
    data: SegmentUpdate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переименовать сегмент специалистов (Только админ). Slug обновляется автоматически."""
    try:
        security.check_admin(current_user, "управлять сегментами специалистов")
    except ForbiddenError as e:
        logger.warning(
            "Unauthorized admin action attempt | "
            f"user_id={current_user['id']} action=update_segment segment_id={segment_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        return await service.update_segment(segment_id, data)
    except SegmentNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete("/segments/{segment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_segment(
    segment_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить сегмент специалистов (Только админ)"""
    try:
        security.check_admin(current_user, "управлять сегментами специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=delete_segment segment_id={segment_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        await service.delete_segment(segment_id)
    except SegmentNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/priority", status_code=status.HTTP_204_NO_CONTENT)
async def set_specialists_priority(
    data: PriorityRankSetRequest,
    service: SpecialistServiceDep,
    role: SpecialistRole = Query(..., description="Роль списка (expert / master)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Задать кураторский порядок выдачи специалистов одной роли (Только админ).

    Порядок id в массиве = порядок выдачи. Специалисты той же роли, ранее
    входившие в список и не попавшие в новый, теряют приоритет."""
    try:
        security.check_admin(current_user, "управлять приоритетом выдачи специалистов")
    except ForbiddenError as e:
        logger.warning(
            "Unauthorized admin action attempt | "
            f"user_id={current_user['id']} action=set_specialists_priority"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        await service.set_priority(role.value, data.ids)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


# --- Self-service endpoints (must be before /{specialist_id}) ---

@router.post("/me", response_model=SpecialistDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_my_profile(
    data: SpecialistSelfCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать профиль специалиста при первом входе (только для user_type=specialist)"""
    if current_user.get("user_type") != "specialist":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Доступно только специалистам")
    try:
        return await service.create_my_profile(current_user["id"], data)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/me", response_model=SpecialistDetailResponse)
async def get_my_profile(
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полный профиль текущего специалиста (аутентифицированный пользователь)"""
    try:
        return await service.get_my_profile(current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/me/avatar", status_code=status.HTTP_200_OK, response_model=AvatarUploadResponse)
async def upload_my_avatar(
    service: SpecialistServiceDep,
    file: UploadFile = File(..., description="Файл аватара (PNG/JPEG/WebP, до 5 МБ)"),
    thumbnail: UploadFile | None = File(None, description="Миниатюра-кружок (PNG, обрезанная Croppie)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить или заменить аватар текущего специалиста"""
    try:
        return await service.upload_my_avatar(current_user["id"], file, thumbnail)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


# Файл ложится в бакет, ни к чему не привязанный, — от засыпания бакета
# сторожит только частота. Выбрать портрет десять раз подряд — уже много.
@router.post("/me/avatar/upload", status_code=status.HTTP_201_CREATED, response_model=AvatarUploadResponse)
@limiter.limit("30/minute")
async def upload_my_avatar_file(
    request: Request,
    service: SpecialistServiceDep,
    file: UploadFile = File(..., description="Файл портрета (PNG/JPEG/WebP, до 5 МБ)"),
    thumbnail: UploadFile | None = File(None, description="Кружок от обрезки (PNG)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить портрет до сохранения: в БД ничего не пишет, отдаёт адреса.

    Поставить его — `PUT /specialists/me/avatar` с этими адресами.
    """
    try:
        return await service.upload_avatar_file(file, thumbnail, user_id=current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/me/avatar", response_model=AvatarUploadResponse)
async def attach_my_avatar(
    data: AvatarFile,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Поставить себе портрет, загруженный через `POST /specialists/me/avatar/upload`."""
    try:
        return await service.attach_avatar(data.avatar_url, data.thumbnail_url, user_id=current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/me/avatar", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_avatar(
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить аватар текущего специалиста"""
    try:
        await service.delete_my_avatar(current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/me", response_model=SpecialistDetailResponse)
async def update_my_profile(
    data: SpecialistSelfUpdate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить собственный профиль специалиста"""
    try:
        return await service.update_my_profile(current_user["id"], data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/me/search-indexing", response_model=SearchIndexingResponse)
async def get_my_search_indexing(
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Показывается ли профиль в поисковиках, и текст согласия для переключателя."""
    try:
        return await service.get_my_search_indexing(current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/me/search-indexing", response_model=SearchIndexingResponse)
async def set_my_search_indexing(
    request: Request,
    data: SearchIndexingUpdate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Дать или отозвать согласие на показ профиля в поисковиках (152-ФЗ ст. 10.1).

    По умолчанию профиль закрыт от индексации. Каждое изменение пишется в
    журнал согласий с версией текста, IP и браузером.
    """
    try:
        return await service.set_my_search_indexing(
            current_user["id"],
            data,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/me/availability", response_model=AvailabilityResponse)
async def set_my_availability(
    data: AvailabilityUpdate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Статус занятости мастера: свободен, занят до даты, не принимает заказы.

    Сохраняется сразу, мимо общей формы профиля. Повторная отправка того же
    статуса продлевает подтверждение «свободен».
    """
    try:
        return await service.set_my_availability(current_user["id"], data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.get("/me/works", response_model=MasterWorksResponse)
async def get_my_works(
    service: MasterWorksServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Прайс мастера для формы кабинета: все его специализации, включая пустые."""
    try:
        return await service.get_my_works(current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.put("/me/works", response_model=MasterWorksResponse)
async def replace_my_works(
    data: MasterWorksReplace,
    service: MasterWorksServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Заменить прайс мастера целиком — как контакты и образование."""
    try:
        return await service.replace_my_works(current_user["id"], data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/me/works/suggest", response_model=list[MasterWorkSuggestion])
async def suggest_my_works(
    service: MasterWorksServiceDep,
    specialization_id: int = Query(..., ge=1),
    q: str = Query("", max_length=WORK_NAME_MAX),
    current_user: dict = Depends(security.get_current_user),
):
    """Подсказки работ из словаря по началу слова; пустой запрос — начало списка."""
    try:
        return await service.suggest(current_user["id"], specialization_id, q)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.put("/me/contacts", response_model=list[ContactResponse])
async def replace_my_contacts(
    data: ContactsReplace,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить контакты текущего специалиста"""
    try:
        contacts = [{"name": c.name, "value": c.value} for c in data.contacts]
        return await service.replace_my_contacts(current_user["id"], contacts)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/me/contacts",
    response_model=list[ContactResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_my_contacts(
    data: ContactsBatchCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить контакты текущему специалисту"""
    try:
        contacts = [{"name": c.name, "value": c.value} for c in data.contacts]
        return await service.add_my_contacts(current_user["id"], contacts)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/me/education", response_model=list[EducationResponse])
async def replace_my_education(
    data: EducationReplace,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить список образований текущего специалиста"""
    try:
        records = [
            {"institution": e.institution, "degree": e.degree, "graduation_year": e.graduation_year}
            for e in data.education
        ]
        return await service.replace_my_education(current_user["id"], records)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/me/education",
    response_model=list[EducationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_my_education(
    data: EducationBatchCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить записи об образовании текущему специалисту"""
    try:
        records = [
            {"institution": e.institution, "degree": e.degree, "graduation_year": e.graduation_year}
            for e in data.education
        ]
        return await service.add_my_education(current_user["id"], records)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/me/cities", response_model=list[CityResponse])
async def get_my_cities(
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Города текущего специалиста (авторизованный пользователь со specialist-записью)"""
    try:
        return await service.get_my_cities(current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/me/cities", response_model=list[CityResponse])
async def set_my_cities(
    data: CitiesSetRequest,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Установить список городов текущего специалиста"""
    try:
        return await service.set_my_cities(current_user["id"], data.city_ids)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CityNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/me/segments", response_model=list[SegmentResponse])
async def set_my_segments(
    data: SegmentIdsSetRequest,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Установить список сегментов текущего специалиста (премиум/бизнес/стандарт и т.п.)"""
    try:
        return await service.set_my_segments(current_user["id"], data.segment_ids)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SegmentNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{specialist_id}/cities", response_model=list[CityResponse])
async def get_specialist_cities(specialist_id: int, service: SpecialistServiceDep):
    """Города специалиста (Публичный)"""
    try:
        return await service.get_cities(specialist_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/{specialist_id}/cities", response_model=list[CityResponse])
async def set_specialist_cities(
    specialist_id: int,
    data: CitiesSetRequest,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Установить список городов специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=set_specialist_cities specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        return await service.set_cities(specialist_id, data.city_ids)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CityNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/{specialist_id}/segments", response_model=list[SegmentResponse])
async def set_specialist_segments(
    specialist_id: int,
    data: SegmentIdsSetRequest,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Установить список сегментов специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=set_specialist_segments specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        return await service.set_segments(specialist_id, data.segment_ids)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SegmentNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{specialist_ref}", response_model=SpecialistDetailResponse)
async def get_specialist(
    specialist_ref: str,
    service: SpecialistServiceDep,
    current_user: dict | None = Depends(security.get_current_user_optional),
):
    """Карточка специалиста по числовому ID или share-коду (/e/{code}) (Публичный).

    Админу дополнительно возвращается login связанного пользователя."""
    specialist_id = resolve_id(specialist_ref)
    if specialist_id is None:
        raise HTTPException(status_code=404, detail="Специалист не найден")
    is_admin = current_user is not None and current_user.get("user_type") == UserType.ADMIN
    specialist = await service.get_specialist_by_id(
        specialist_id, include_login=is_admin, public_only=not is_admin
    )
    if not specialist:
        raise HTTPException(status_code=404, detail="Специалист не найден")
    return specialist


# --- Admin: specialist CRUD ---

@router.post("/", response_model=SpecialistDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_specialist(
    data: SpecialistCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "создавать специалистов")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=create_specialist")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    
    return await service.create_specialist(data)


@router.patch("/{specialist_id}", response_model=SpecialistDetailResponse)
async def update_specialist(
    specialist_id: int,
    data: SpecialistUpdate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Редактировать специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=update_specialist specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    
    try:
        return await service.update_specialist(specialist_id, data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{specialist_id}/avatar", status_code=status.HTTP_200_OK, response_model=AvatarUploadResponse)
async def upload_specialist_avatar(
    specialist_id: int,
    service: SpecialistServiceDep,
    file: UploadFile = File(..., description="Файл аватара (PNG/JPEG/WebP, до 5 МБ)"),
    thumbnail: UploadFile | None = File(None, description="Миниатюра-кружок (PNG, обрезанная Croppie)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить или заменить аватар специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=upload_specialist_avatar specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        return await service.upload_avatar(specialist_id, file, thumbnail)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _require_avatar_admin(current_user: dict, specialist_id: int, action: str) -> None:
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action={action} specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))


@router.post(
    "/{specialist_id}/avatar/upload",
    status_code=status.HTTP_201_CREATED,
    response_model=AvatarUploadResponse,
)
@limiter.limit("30/minute")
async def upload_specialist_avatar_file(
    request: Request,
    specialist_id: int,
    service: SpecialistServiceDep,
    file: UploadFile = File(..., description="Файл портрета (PNG/JPEG/WebP, до 5 МБ)"),
    thumbnail: UploadFile | None = File(None, description="Кружок от обрезки (PNG)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить портрет специалиста до сохранения (Только админ): в БД ничего не пишет."""
    _require_avatar_admin(current_user, specialist_id, "upload_specialist_avatar_file")
    try:
        return await service.upload_avatar_file(file, thumbnail, specialist_id=specialist_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{specialist_id}/avatar", response_model=AvatarUploadResponse)
async def attach_specialist_avatar(
    specialist_id: int,
    data: AvatarFile,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Поставить специалисту портрет, загруженный через `POST /{id}/avatar/upload` (Только админ)."""
    _require_avatar_admin(current_user, specialist_id, "attach_specialist_avatar")
    try:
        return await service.attach_avatar(data.avatar_url, data.thumbnail_url, specialist_id=specialist_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{specialist_id}/avatar", status_code=status.HTTP_204_NO_CONTENT)
async def delete_specialist_avatar(
    specialist_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить аватар специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=delete_specialist_avatar specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        await service.delete_avatar(specialist_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{specialist_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_specialist(
    specialist_id: int,
    service: SpecialistServiceDep,
    user_service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удаление специалиста (только админ).

    Если за карточкой стоит пользователь, удаляется его аккаунт — тем же путём,
    что `DELETE /users/me`: 30 дней на возврат, потом зачистка. Пометить одну
    карточку значило оставить живой аккаунт без профиля. Карточка без
    пользователя (заведена админом) удаляется сама, как раньше.
    """
    try:
        security.check_admin(current_user, "удалять специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=delete_specialist specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    if await user_service.delete_specialist_account(specialist_id, current_user) is not None:
        return

    try:
        await service.delete_specialist(specialist_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


# --- Contacts ---

# NOTE: /me/contacts MUST be declared before /{specialist_id}/contacts to prevent
# FastAPI from attempting to coerce the literal "me" as an integer path parameter.

@router.get("/me/contacts", response_model=list[ContactResponse])
async def get_my_contacts(
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Контакты текущего специалиста (авторизованный пользователь со specialist-записью)"""
    try:
        return await service.get_my_contacts(current_user["id"])
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/{specialist_id}/contacts",
    response_model=list[ContactResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_contacts(
    specialist_id: int,
    data: ContactsBatchCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Пакетно добавить контакты специалисту (Только админ)"""
    try:
        security.check_admin(current_user, "добавлять контакты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=add_contacts specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        return await service.add_contacts(specialist_id, data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/{specialist_id}/contacts", response_model=list[ContactResponse])
async def replace_contacts(
    specialist_id: int,
    data: ContactsReplace,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить контакты специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=replace_contacts specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    contacts = [{"name": c.name, "value": c.value} for c in data.contacts]
    try:
        return await service.replace_contacts(specialist_id, contacts)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{specialist_id}/contacts", response_model=list[ContactResponse])
async def get_contacts(
    specialist_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Все контакты специалиста по ID (Только админ)"""
    try:
        security.check_admin(current_user, "просматривать контакты специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=get_contacts specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        return await service.get_contacts_by_specialist_id(specialist_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/me/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_contact(
    contact_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить свой контакт"""
    try:
        await service.delete_my_contact(current_user["id"], contact_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SpecialistContactNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{specialist_id}/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_contact(
    specialist_id: int,
    contact_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить контакт специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=delete_contact specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        await service.delete_contact(specialist_id, contact_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SpecialistContactNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/{specialist_id}/education", response_model=list[EducationResponse])
async def replace_specialist_education(
    specialist_id: int,
    data: EducationReplace,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить список образований специалиста (admin)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=replace_specialist_education specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        records = [
            {"institution": e.institution, "degree": e.degree, "graduation_year": e.graduation_year}
            for e in data.education
        ]
        return await service.replace_education(specialist_id, records)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/{specialist_id}/education",
    response_model=list[EducationResponse],
    status_code=status.HTTP_201_CREATED,
)
async def add_specialist_education(
    specialist_id: int,
    data: EducationBatchCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить записи об образовании специалисту (admin)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action attempt | user_id={current_user['id']} "
            f"action=add_specialist_education specialist_id={specialist_id}"
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        records = [
            {"institution": e.institution, "degree": e.degree, "graduation_year": e.graduation_year}
            for e in data.education
        ]
        return await service.add_education(specialist_id, records)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
