"""Комплектация в админке: проекты и заявки всех дизайнеров, только чтение.

Клиента дизайнера здесь нет ни в одной модели: его имя и телефон не видит ни
одна компания, и админке они тоже не показываются. Предложения — та же
`OfferResponse`, что получает дизайнер.
"""

from datetime import date, datetime

from pydantic import BaseModel

from app.models.procurement import (
    CategorySource,
    OfferResponse,
    OfferStatus,
    ProjectFileResponse,
    ProjectStatus,
    RequestStatus,
)


class AdminProcurementDesigner(BaseModel):
    id: int
    name: str
    phone: str | None = None
    avatar_url: str | None = None


class AdminProcurementRequestRow(BaseModel):
    id: int
    project_id: int
    title: str
    status: RequestStatus
    category_name: str | None = None
    designer: AdminProcurementDesigner
    offers_count: int
    # Компании, чьи предложения дизайнер выбрал, через запятую; null — никого.
    accepted_company_name: str | None = None
    created_at: datetime
    updated_at: datetime


class AdminProcurementRequestList(BaseModel):
    items: list[AdminProcurementRequestRow]
    total: int
    offset: int
    limit: int


class AdminRequestRecipient(BaseModel):
    """Одна компания в воронке заявки: письмо → открыла → ответила.

    Компании, которым заявку разослали, плюс ответившие без рассылки (заявка стала видна
    им позже — новая категория товаров, — или ответили до миграции 206).
    """

    company_id: int
    company_name: str
    # Когда заявку разослали этой компании; null — ответила, не получив рассылки.
    notified_at: datetime | None = None
    # sent | bounced | failed | disabled | no_address | not_allowed; null — до миграции 214
    # или процесс умер между захватом и отправкой.
    email_status: str | None = None
    email_error: str | None = None
    email_at: datetime | None = None
    viewed: bool = False
    # Первое открытие и откуда: email | push | cabinet; null при viewed — открыли до 214.
    first_viewed_at: datetime | None = None
    first_source: str | None = None
    offer_status: OfferStatus | None = None
    offer_at: datetime | None = None


class AdminProcurementRequest(AdminProcurementRequestRow):
    text: str
    budget_kopecks: int | None = None
    deadline: date | None = None
    category_source: CategorySource
    city_name: str | None = None
    project_status: ProjectStatus
    # Скольким компаниям заявка видна сейчас; без категории — null.
    companies_count: int | None = None
    closed_at: datetime | None = None
    project_files: list[ProjectFileResponse] = []
    offers: list[OfferResponse] = []
    recipients: list[AdminRequestRecipient] = []


class AdminEmailProblem(BaseModel):
    """Кабинет, чья почта отвечает отказом: последний отказ за срок плашки."""

    user_id: int
    user_type: str
    company_id: int | None = None
    specialist_id: int | None = None
    name: str
    address: str
    reason: str
    diagnostic: str | None = None
    bounced_at: datetime
    bounces_count: int
    # Человек нажал «Я проверил адрес» — после этого отказов не было.
    dismissed_at: datetime | None = None


class AdminProcurementProjectRow(BaseModel):
    id: int
    status: ProjectStatus
    city_name: str | None = None
    designer: AdminProcurementDesigner
    requests_count: int
    open_requests_count: int
    offers_count: int
    created_at: datetime
    updated_at: datetime


class AdminProcurementProjectList(BaseModel):
    items: list[AdminProcurementProjectRow]
    total: int
    offset: int
    limit: int


class AdminProcurementProject(BaseModel):
    id: int
    status: ProjectStatus
    city_name: str | None = None
    designer: AdminProcurementDesigner
    created_at: datetime
    updated_at: datetime
    files: list[ProjectFileResponse] = []
    requests: list[AdminProcurementRequestRow] = []
