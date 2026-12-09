"""Комплектация, сторона компании (NEC-617). Только веб-кабинет: см. build_web()."""

from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status

from app.database import get_db_pool
from app.models.company_directions import (
    DirectionsParseRequest,
    DirectionsParseResponse,
    DirectionsPreview,
    DirectionsPreviewRequest,
    DirectionsResponse,
    DirectionsSave,
)
from app.models.procurement import (
    MAX_DB_ID,
    THREAD_PAGE_DEFAULT,
    THREAD_PAGE_MAX,
    CategoryOption,
    CompanyCategory,
    CompanyContact,
    CompanyContactInput,
    CompanyOfferResponse,
    CompanyRequestListResponse,
    CompanyRequestResponse,
    CompanyTabCounts,
    FileInitRequest,
    NewCountResponse,
    OfferInput,
    PathId,
    PdfUploadResponse,
    ProcurementMessageCreate,
    ProcurementMessageEdit,
    ProcurementMessageListResponse,
    ProcurementMessageResponse,
    UploadedFileResponse,
)
from app.repositories.procurement import ProcurementRepository
from app.services.company_directions import CompanyDirectionsService
from app.services.procurement_company import ProcurementCompanyService
from app.services.procurement_contacts import ProcurementContactsService
from app.services.procurement_notifications import build_notifier
from app.utils import security
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/procurement/company", tags=["Procurement: company"])


def get_company_service(request: Request, pool: asyncpg.Pool = Depends(get_db_pool)) -> ProcurementCompanyService:
    events = getattr(request.app.state, "procurement_events", None)
    redis = getattr(request.app.state, "redis", None)
    return ProcurementCompanyService(pool, ProcurementRepository(pool), notifier=build_notifier(pool, events, redis))


ServiceDep = Annotated[ProcurementCompanyService, Depends(get_company_service)]


@router.get("/requests", response_model=CompanyRequestListResponse)
async def list_requests(
    service: ServiceDep,
    tab: Literal["new", "mine", "won", "closed"] = "new",
    q: str | None = Query(None, max_length=100),
    sort: Literal["new", "deadline", "budget"] = "new",
    offset: int = Query(0, ge=0, le=MAX_DB_ID),
    limit: int = Query(20, ge=1, le=100),
    category_id: int | None = Query(None, ge=1, le=MAX_DB_ID),
    current_user: dict = Depends(security.get_current_user),
):
    """Заявки подходящих компании категорий. `q` ищет по тексту заявки."""
    return await service.list_requests(current_user, tab, q, sort, offset, limit, category_id)


@router.get("/requests/categories")
async def request_categories(
    service: ServiceDep,
    tab: Literal["new", "mine", "won", "closed"] = "new",
    q: str | None = Query(None, max_length=100),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.request_categories(current_user, tab, q)


# Объявлен до /requests/{request_id}: иначе «new-count» разбирался бы как id.
@router.get("/requests/new-count", response_model=NewCountResponse)
async def new_count(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    return await service.new_count(current_user)


# Тоже до /requests/{request_id}.
@router.get("/requests/tab-counts", response_model=CompanyTabCounts, response_model_exclude_none=True)
async def tab_counts(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    """Сколько заявок на каждой вкладке: числа в подписях вкладок."""
    return await service.tab_counts(current_user)


@router.post("/requests/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    await service.mark_all_read(current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/requests/{request_id}", response_model=CompanyRequestResponse)
async def get_request(
    request_id: PathId,
    service: ServiceDep,
    response: Response,
    from_: Literal["email", "push"] | None = Query(None, alias="from"),
    current_user: dict = Depends(security.get_current_user),
):
    """`from` — метка ссылки из письма или пуша: откуда компания пришла на заявку впервые."""
    response.headers["Cache-Control"] = "private, no-store"
    return await service.get_request(current_user, request_id, from_ or "cabinet")


@router.put("/requests/{request_id}/offer", response_model=CompanyOfferResponse)
@limiter.limit("30/minute")
async def put_offer(
    request: Request,
    request_id: PathId,
    body: OfferInput,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.put_offer(current_user, request_id, body)


@router.delete("/requests/{request_id}/offer", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def withdraw_offer(
    request: Request,
    request_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    await service.withdraw_offer(current_user, request_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Фото и PDF своего товара: файл загружается при выборе, адрес сверяется в PUT предложения.
@router.post("/files/images", response_model=UploadedFileResponse, status_code=201)
@limiter.limit("60/minute")
async def upload_offer_image(
    request: Request,
    service: ServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.upload_image(current_user, file)


@router.post("/files/pdf", response_model=PdfUploadResponse, status_code=201)
@limiter.limit("60/minute")
async def init_offer_pdf(
    request: Request,
    body: FileInitRequest,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.init_pdf(current_user)


def get_contacts_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> ProcurementContactsService:
    return ProcurementContactsService(pool)


ContactsDep = Annotated[ProcurementContactsService, Depends(get_contacts_service)]


@router.get("/contacts", response_model=list[CompanyContact])
async def list_contacts(service: ContactsDep, current_user: dict = Depends(security.get_current_user)):
    return await service.list_contacts(current_user)


@router.post("/contacts", response_model=CompanyContact, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_contact(
    request: Request,
    response: Response,
    body: CompanyContactInput,
    service: ContactsDep,
    current_user: dict = Depends(security.get_current_user),
):
    contact, created = await service.create(current_user, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return contact


@router.patch("/contacts/{contact_id}", response_model=CompanyContact)
@limiter.limit("30/minute")
async def update_contact(
    request: Request,
    contact_id: PathId,
    body: CompanyContactInput,
    service: ContactsDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.update(current_user, contact_id, body)


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def delete_contact(
    request: Request,
    contact_id: PathId,
    service: ContactsDep,
    current_user: dict = Depends(security.get_current_user),
):
    await service.delete(current_user, contact_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def get_directions_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyDirectionsService:
    return CompanyDirectionsService(pool)


DirectionsDep = Annotated[CompanyDirectionsService, Depends(get_directions_service)]


@router.get("/directions", response_model=DirectionsResponse)
async def get_directions(service: DirectionsDep, current_user: dict = Depends(security.get_current_user)):
    """Описание компании и направления, по которым ей приходят заявки. Пусто, пока не сохраняли."""
    return await service.get(current_user)


@router.get("/directions/categories", response_model=list[CategoryOption])
async def direction_categories(service: DirectionsDep, current_user: dict = Depends(security.get_current_user)):
    """Категории каталога, которые можно приписать тегу направления."""
    return await service.categories(current_user)


@router.post("/directions/parse", response_model=DirectionsParseResponse)
@limiter.limit("10/minute")
async def parse_directions(
    request: Request,
    body: DirectionsParseRequest,
    service: DirectionsDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Нейросеть делит описание на направления и подбирает тегам категории. Ничего не сохраняет."""
    return await service.parse(current_user, body.text)


@router.post("/directions/preview", response_model=DirectionsPreview)
@limiter.limit("60/minute")
async def preview_directions(
    request: Request,
    body: DirectionsPreviewRequest,
    service: DirectionsDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Счёт для набора на экране: товары в каталоге и сколько открытых заявок подойдёт."""
    return await service.preview(current_user, body.directions)


@router.put("/directions", response_model=DirectionsResponse)
@limiter.limit("30/minute")
async def save_directions(
    request: Request,
    body: DirectionsSave,
    service: DirectionsDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Набор пишется целиком: то, что компания видит на экране."""
    return await service.save(current_user, body)


@router.get("/categories/mine", response_model=list[CompanyCategory])
async def my_categories(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    return await service.my_categories(current_user)


@router.get("/requests/{request_id}/messages", response_model=ProcurementMessageListResponse)
async def list_request_messages(
    request_id: PathId,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=THREAD_PAGE_MAX)] = THREAD_PAGE_DEFAULT,
    mark_read: bool = True,
):
    return await service.list_request_messages(
        current_user, request_id, before_id=before_id, limit=limit, mark_read=mark_read
    )


@router.post("/requests/{request_id}/messages/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_chat_read(
    request_id: PathId,
    through_id: Annotated[int, Query(ge=1, le=9_223_372_036_854_775_807)],
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    await service.mark_chat_read(current_user, request_id, through_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/requests/{request_id}/messages",
    response_model=ProcurementMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/minute")
async def send_request_message(
    request: Request,
    request_id: PathId,
    body: ProcurementMessageCreate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.send_request_message(current_user, request_id, body)


@router.patch(
    "/requests/{request_id}/messages/{message_id}",
    response_model=ProcurementMessageResponse,
)
@limiter.limit("60/minute")
async def edit_request_message(
    request: Request,
    request_id: PathId,
    message_id: PathId,
    body: ProcurementMessageEdit,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.edit_request_message(current_user, request_id, message_id, body)

