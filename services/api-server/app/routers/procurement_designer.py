"""Комплектация, сторона дизайнера (NEC-616). Только веб-кабинет: см. build_web()."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status

from app.database import get_db_pool
from app.models.procurement import (
    MAX_DB_ID,
    THREAD_PAGE_DEFAULT,
    THREAD_PAGE_MAX,
    CategoryOption,
    DesignerNewCount,
    FileInitRequest,
    FileOrder,
    FilesAttach,
    OfferHistoryResponse,
    ParseRequest,
    ParseResponse,
    PathId,
    PdfUploadResponse,
    ProcurementMessageCreate,
    ProcurementMessageEdit,
    ProcurementMessageListResponse,
    ProcurementMessageResponse,
    ProcurementThreadSummary,
    ProjectCreate,
    ProjectFileResponse,
    ProjectListResponse,
    ProjectResponse,
    ProjectStatus,
    ProjectUpdate,
    RequestsAdd,
    RequestSplit,
    RequestUpdate,
    ReviewRequest,
    ReviewResponse,
    UploadedFileResponse,
)
from app.repositories.procurement import ProcurementRepository
from app.repositories.specialists import SpecialistRepository
from app.services.procurement_categorizer import RequestCategorizer
from app.services.procurement_designer import ProcurementDesignerService
from app.services.procurement_files import ProcurementFilesService
from app.services.procurement_notifications import build_notifier
from app.utils import security
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/procurement", tags=["Procurement: designer"])


def _build_designer(pool: asyncpg.Pool, events=None) -> ProcurementDesignerService:
    repo = ProcurementRepository(pool)
    notifier = build_notifier(pool, events)
    # Позиция без категории: schedule() -> нейросеть -> on_categorized -> рассылка проекта.
    categorizer = RequestCategorizer(
        pool, repo, on_categorized=notifier.notify_new_request, on_failed=notifier.notify_category_failed
    )
    return ProcurementDesignerService(pool, repo, SpecialistRepository(pool), categorizer, notifier)


def get_designer_service(request: Request, pool: asyncpg.Pool = Depends(get_db_pool)) -> ProcurementDesignerService:
    return _build_designer(pool, getattr(request.app.state, "procurement_events", None))


ServiceDep = Annotated[ProcurementDesignerService, Depends(get_designer_service)]


def get_files_service(request: Request, pool: asyncpg.Pool = Depends(get_db_pool)) -> ProcurementFilesService:
    events = getattr(request.app.state, "procurement_events", None)
    return ProcurementFilesService(pool, ProcurementRepository(pool), _build_designer(pool, events))


FilesDep = Annotated[ProcurementFilesService, Depends(get_files_service)]


@router.get("/new-count", response_model=DesignerNewCount)
async def new_count(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    """Новые предложения по активным проектам, для значка в меню."""
    return await service.new_count(current_user)


@router.get("/categories", response_model=list[CategoryOption])
async def categories(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    """Категории для выбора: путь и сколько компаний в ней продаёт."""
    return await service.categories(current_user)


@router.get("/projects", response_model=ProjectListResponse)
async def list_projects(
    service: ServiceDep,
    status: ProjectStatus = ProjectStatus.ACTIVE,
    offset: int = Query(0, ge=0, le=MAX_DB_ID),
    limit: int = Query(20, ge=1, le=100),
    q: str | None = Query(None, max_length=120),
    current_user: dict = Depends(security.get_current_user),
):
    """Проекты дизайнера; `q` ищет по названию, заказчику и тексту заявок."""
    return await service.list_projects(current_user, status.value, offset, limit, q)


@router.post("/projects", response_model=ProjectResponse, status_code=201)
@limiter.limit("30/minute")
async def create_project(
    request: Request,
    body: ProjectCreate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.create_project(current_user, body)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.get_project(current_user, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: PathId,
    body: ProjectUpdate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.update_project(current_user, project_id, body)


@router.post("/projects/{project_id}/close", response_model=ProjectResponse)
async def close_project(
    project_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Закрыть проект: компании больше не отвечают. Открывается обратно через `/reopen`."""
    return await service.close_project(current_user, project_id)


@router.post("/projects/{project_id}/reopen", response_model=ProjectResponse)
async def reopen_project(
    project_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.reopen_project(current_user, project_id)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(
    project_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
) -> Response:
    await service.delete_project(current_user, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/parse", response_model=ParseResponse)
@limiter.limit("20/minute")
async def parse(
    request: Request,
    body: ParseRequest,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Свободный текст → заявки с категориями. Ничего не сохраняет: дизайнер смотрит разбор и отправляет."""
    return await service.parse(current_user, body)


@router.post("/review", response_model=ReviewResponse)
@limiter.limit("20/minute")
async def review(
    request: Request,
    body: ReviewRequest,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Проверить список заявок перед отправкой. Возвращает предложения, не меняет проект."""
    return await service.review(current_user, body)


@router.post("/projects/{project_id}/requests", response_model=ProjectResponse, status_code=201)
@limiter.limit("30/minute")
async def add_requests(
    request: Request,
    project_id: PathId,
    body: RequestsAdd,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить заявки в открытый проект; ответ — проект целиком."""
    return await service.add_requests(current_user, project_id, body)


@router.patch("/requests/{request_id}", response_model=ProjectResponse)
async def update_request(
    request_id: PathId,
    body: RequestUpdate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Текст, категория, закрыть (`closed: true`) или открыть снова."""
    return await service.update_request(current_user, request_id, body)


@router.post("/requests/{request_id}/split", response_model=ProjectResponse)
@limiter.limit("30/minute")
async def split_request(
    request: Request,
    request_id: PathId,
    body: RequestSplit,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Применить подтверждённое разделение, сохранив исходную строку и её предложения."""
    return await service.split_request(current_user, request_id, body)


@router.delete("/requests/{request_id}", response_model=ProjectResponse)
async def delete_request(
    request_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить заявку без предложений. Заявку с предложениями можно закрыть."""
    return await service.delete_request(current_user, request_id)


@router.get("/requests/{request_id}/project")
async def request_project(
    request_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
) -> dict:
    """Проект по id его заявки: ссылки из старых писем вели на экран заявки."""
    return {"project_id": await service.project_id_by_request(current_user, request_id)}


@router.get("/offers/{offer_id}/history", response_model=OfferHistoryResponse)
async def offer_history(
    offer_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Все изменения предложения от новых к старым; чужое предложение — 404."""
    return await service.offer_history(current_user, offer_id)


@router.post("/offers/{offer_id}/reject", response_model=ProjectResponse)
async def reject_offer(
    offer_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.reject_offer(current_user, offer_id)


@router.post("/offers/{offer_id}/unreject", response_model=ProjectResponse)
async def unreject_offer(
    offer_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.unreject_offer(current_user, offer_id)


@router.post("/offers/{offer_id}/accept", response_model=ProjectResponse)
async def accept_offer(
    offer_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Выбрать предложение целиком: компания получает уведомление, проект остаётся открытым."""
    return await service.accept_offer(current_user, offer_id)


@router.post("/offers/{offer_id}/unaccept", response_model=ProjectResponse)
async def unaccept_offer(
    offer_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Снять выбор с предложения."""
    return await service.unaccept_offer(current_user, offer_id)


# ---------------------------------------------------------------------------
# Файлы проекта
# ---------------------------------------------------------------------------


# Загрузка сразу при выборе: файл ложится в бакет, строки в БД нет. Лимит «20 на проект»
# держит привязка, а эту ступень ограничивает только частота.
@router.post("/files/images", response_model=UploadedFileResponse, status_code=201)
@limiter.limit("60/minute")
async def upload_procurement_image(
    request: Request,
    files: FilesDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    """Картинка через обработку (поворот, ресайз, превью); адреса потом присылаются привязкой."""
    return await files.upload_image(current_user, file)


@router.post("/files/pdf", response_model=PdfUploadResponse, status_code=201)
@limiter.limit("60/minute")
async def init_procurement_pdf(
    request: Request,
    body: FileInitRequest,
    files: FilesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """PDF: подписанная форма для прямой загрузки в S3 и адрес будущего файла."""
    return await files.init_pdf(current_user, body)


@router.post("/projects/{project_id}/files", response_model=list[ProjectFileResponse], status_code=201)
async def attach_project_files(
    project_id: PathId,
    body: FilesAttach,
    files: FilesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Привязать загруженные файлы к проекту как общие; ответ — все общие файлы."""
    return await files.attach_to_project(current_user, project_id, body.files)


@router.put("/projects/{project_id}/files/order", response_model=list[ProjectFileResponse])
async def reorder_project_files(
    project_id: PathId,
    body: FileOrder,
    files: FilesDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await files.reorder(current_user, project_id, body)


@router.delete("/projects/{project_id}/files/{file_id}", status_code=204)
async def delete_project_file(
    project_id: PathId,
    file_id: PathId,
    files: FilesDep,
    current_user: dict = Depends(security.get_current_user),
) -> Response:
    await files.delete(current_user, project_id, file_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Обсуждение заявок (чат дизайнера и компании)
# ---------------------------------------------------------------------------


@router.get("/projects/{project_id}/threads", response_model=list[ProcurementThreadSummary])
async def list_project_threads(
    project_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.list_project_threads(current_user, project_id)


@router.get("/requests/{request_id}/messages/{company_id}", response_model=ProcurementMessageListResponse)
async def list_request_messages(
    request_id: PathId,
    company_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=THREAD_PAGE_MAX)] = THREAD_PAGE_DEFAULT,
):
    return await service.list_request_messages(
        current_user, request_id, company_id, before_id=before_id, limit=limit
    )


@router.post(
    "/requests/{request_id}/messages/{company_id}",
    response_model=ProcurementMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/minute")
async def send_request_message(
    request: Request,
    request_id: PathId,
    company_id: PathId,
    body: ProcurementMessageCreate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.send_request_message(current_user, request_id, company_id, body)


@router.patch(
    "/requests/{request_id}/messages/{company_id}/{message_id}",
    response_model=ProcurementMessageResponse,
)
@limiter.limit("60/minute")
async def edit_request_message(
    request: Request,
    request_id: PathId,
    company_id: PathId,
    message_id: PathId,
    body: ProcurementMessageEdit,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.edit_request_message(current_user, request_id, company_id, message_id, body)

