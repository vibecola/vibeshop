"""Заявки комплектации и предложения со стороны компании.

Категория заявки определяет доступ. Телефон дизайнера доступен с момента
выбора предложения конкретной компании по этой заявке.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import asyncpg
from fastapi import HTTPException, UploadFile

from app.models.activity import ActivityAction, ActivityEntity
from app.models.procurement import (
    THREAD_PAGE_DEFAULT,
    CompanyCategory,
    CompanyOfferResponse,
    CompanyRequestListItem,
    CompanyRequestListResponse,
    CompanyRequestResponse,
    CompanyTabCounts,
    ContactMode,
    NewCountResponse,
    OfferInput,
    OfferItemInput,
    OfferStatus,
    PdfUploadResponse,
    ProcurementMessageCreate,
    ProcurementMessageEdit,
    ProcurementMessageListResponse,
    ProcurementMessageResponse,
    ProjectFileResponse,
    RequestContact,
    RequestMatch,
    RequestSpecialist,
    RequestStatus,
    UploadedFileResponse,
    ValueKind,
)
from app.repositories.companies import CompanyRepository
from app.repositories.procurement import ProcurementRepository, RequestClosed
from app.services import procurement_uploads
from app.services.activity import record_user_activity
from app.services.file_release import schedule_release
from app.services.procurement_shared import (
    CHAT_CLOSED_DETAIL,
    custom_file_urls,
    offer_item,
    resolve_company_id,
    spawn,
)
from app.services.procurement_uploads import verify_uploaded
from app.utils.logging import get_logger
from app.utils.procurement_outcome import offer_outcome

if TYPE_CHECKING:
    from app.services.procurement_notifications import ProcurementNotifier

logger = get_logger("services.procurement_company")

NOT_FOUND_DETAIL = "Заявка не найдена"
CLOSED_DETAIL = "Заявка закрыта, предложения больше не принимаются"


def _public_offer_status(status: str | None) -> str | None:
    return "sent" if status == OfferStatus.REJECTED else status


def _match(row: dict) -> RequestMatch | None:
    """Почему заявка у компании. Каталог главнее направления; ни того ни другого — заявка
    держится в ленте только своим предложением (закрытая или после смены категории)."""
    products = int(row.get("match_catalog_products") or 0)
    if products > 0:
        return RequestMatch(kind="catalog", catalog_products=products)
    if row.get("match_direction_title"):
        return RequestMatch(kind="direction", direction=row["match_direction_title"])
    return None


def _list_item_fields(row: dict) -> dict:
    offer_status = _public_offer_status(row.get("my_offer_status"))
    return {
        "id": row["id"],
        "title": row["text"],
        "designer_name": row.get("designer_name"),
        "designer_avatar_url": row.get("designer_avatar_url"),
        "last_activity_at": row.get("last_activity_at"),
        "last_message_preview": row.get("last_message_preview"),
        "needs_attention": bool(row.get("needs_attention")),
        "text": row["text"],
        "category_id": row.get("category_id"),
        "category_name": row.get("category_name"),
        "budget_kopecks": row.get("budget_kopecks"),
        "deadline": row.get("deadline"),
        "city_name": row.get("city_name"),
        "status": row["status"],
        "created_at": row["created_at"],
        "closed_at": row.get("closed_at"),
        "my_offer_status": offer_status,
        "files_count": row.get("files_count") or 0,
        "changed_since_offer": bool(row.get("changed_since_offer")),
        "outcome": offer_outcome(row["status"], offer_status),
        "is_unread": bool(row.get("is_unread")),
        "unread_messages_count": int(row.get("unread_messages_count") or 0),
        "offers_count": int(row.get("offers_count") or 0),
        "match": _match(row),
    }


def _company_offer(row: dict, items: list[dict]) -> CompanyOfferResponse:
    return CompanyOfferResponse(
        id=row["id"],
        status=_public_offer_status(row["status"]),
        items=[offer_item(i) for i in items],
        delivery_terms=row.get("delivery_terms"),
        service_terms=row.get("service_terms"),
        comment=row.get("comment"),
        terms=row.get("terms"),
        delivery_date=row.get("delivery_date"),
        manager_name=row["manager_name"],
        manager_phone=row["manager_phone"],
        reward_kind=row.get("reward_kind"),
        reward_value=row.get("reward_value"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _file(row: dict) -> ProjectFileResponse:
    return ProjectFileResponse(**{k: row.get(k) for k in ProjectFileResponse.model_fields})


class ProcurementCompanyService:
    def __init__(
        self,
        pool: asyncpg.Pool,
        repo: ProcurementRepository,
        notifier: ProcurementNotifier | None = None,
        companies: CompanyRepository | None = None,
    ):
        self.pool = pool
        self.repo = repo
        self.companies = companies or CompanyRepository(pool)
        self.notifier = notifier

    async def _company_id(self, user: dict) -> int:
        return await resolve_company_id(user, self.companies)

    async def _visible(self, request_id: int, company_id: int) -> dict:
        row = await self.repo.get_request_for_company(request_id, company_id)
        if not row:
            raise HTTPException(status_code=404, detail=NOT_FOUND_DETAIL)
        return row

    # ------------------------------------------------------------------
    # Лента
    # ------------------------------------------------------------------
    async def list_requests(
        self,
        user: dict,
        tab: str,
        q: str | None,
        sort: str,
        offset: int,
        limit: int,
        category_id: int | None = None,
    ) -> CompanyRequestListResponse:
        company_id = await self._company_id(user)
        filters = {"category_id": category_id} if category_id is not None else {}
        rows, total = await self.repo.list_requests_for_company(company_id, tab, q, sort, offset, limit, **filters)
        return CompanyRequestListResponse(
            items=[CompanyRequestListItem(**_list_item_fields(r)) for r in rows],
            total=total,
            offset=offset,
            limit=limit,
        )

    async def request_categories(self, user: dict, tab: str, q: str | None) -> list[dict]:
        company_id = await self._company_id(user)
        return await self.repo.list_company_request_categories(company_id, tab, q)

    async def new_count(self, user: dict) -> NewCountResponse:
        company_id = await self._company_id(user)
        return NewCountResponse(count=await self.repo.count_new_for_company(company_id))

    async def tab_counts(self, user: dict) -> CompanyTabCounts:
        company_id = await self._company_id(user)
        return CompanyTabCounts(**await self.repo.count_tabs_for_company(company_id))

    async def mark_all_read(self, user: dict) -> None:
        company_id = await self._company_id(user)
        await self.repo.mark_company_chats_read(company_id)

    async def mark_chat_read(self, user: dict, request_id: int, through_id: int) -> None:
        company_id = await self._company_id(user)
        await self._visible(request_id, company_id)
        await self.repo.mark_company_chat_read(company_id, request_id, through_id)

    async def my_categories(self, user: dict) -> list[CompanyCategory]:
        company_id = await self._company_id(user)
        rows = await self.repo.list_company_categories(company_id)
        return [
            CompanyCategory(
                id=r["id"], name=r["name"], parent_id=r.get("parent_id"), has_products=bool(r.get("has_products"))
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Карточка
    # ------------------------------------------------------------------
    async def _my_offer(self, request_id: int, company_id: int) -> CompanyOfferResponse | None:
        offer = await self.repo.get_company_offer(request_id, company_id)
        if not offer:
            return None
        items = await self.repo.list_offer_items([offer["id"]])
        return _company_offer(offer, items)

    async def get_request(self, user: dict, request_id: int, source: str = "cabinet") -> CompanyRequestResponse:
        """`source` — откуда компания пришла (`email|push|cabinet`), пишется при первом открытии."""
        company_id = await self._company_id(user)
        row = await self._visible(request_id, company_id)
        seen_at = row.get("content_at") or row["created_at"]
        if row.get("my_offer_status") == OfferStatus.ACCEPTED:
            decision_at = row.get("my_offer_accepted_at") or row.get("my_offer_updated_at")
            if decision_at is not None:
                seen_at = max(seen_at, decision_at)
        viewed = await self.repo.mark_viewed_by_company(request_id, company_id, seen_at, source)
        if viewed and self.notifier is not None:
            # Число непрочитанных в меню сменилось: другие вкладки компании должны это увидеть.
            self.notifier.signal_users(request_id, "request_viewed", [user["id"]])
        files = await self.repo.list_files(row["project_id"], ready_only=True)
        my_offer = await self._my_offer(request_id, company_id)
        # Компании всегда показан дизайнер, а не заказчик. Телефон — только когда дизайнер выбрал её
        # предложение: иначе каждая компания категории звонила бы ему с первого дня, а выбирает он.
        # Компании, которую не выбрали, номер не нужен — и после снятия выбора он снова скрыт.
        chosen = (
            row.get("my_offer_status") == OfferStatus.ACCEPTED
            and my_offer is not None and my_offer.status == OfferStatus.ACCEPTED
        )
        contact = RequestContact(
            mode=ContactMode.DESIGNER,
            name=row["designer_name"],
            phone=row.get("designer_phone") if chosen else None,
            specialist_id=row["specialist_id"],
        )
        return CompanyRequestResponse(
            **_list_item_fields(
                row
                | {
                    "files_count": len(files),
                    "is_unread": False,
                    "my_offer_status": my_offer.status if my_offer else None,
                }
            ),
            files=[_file(f) for f in files],
            contact=contact,
            specialist=RequestSpecialist(
                id=row["specialist_id"], full_name=row["designer_name"], avatar_url=row.get("designer_avatar_url")
            ),
            my_offer=my_offer,
            reward_allowed=True,
        )

    # ------------------------------------------------------------------
    # Файлы своей позиции
    # ------------------------------------------------------------------
    async def _can_answer(self, user: dict) -> None:
        """Грузить файлы может только компания, которой раздел открыт: иначе это бесплатный хостинг."""
        company_id = await self._company_id(user)
        if not await self.repo.company_can_answer(company_id):
            raise HTTPException(status_code=403, detail="Отвечать на заявки можно после проверки компании")

    async def upload_image(self, user: dict, file: UploadFile) -> UploadedFileResponse:
        await self._can_answer(user)
        return await procurement_uploads.upload_image(file)

    async def init_pdf(self, user: dict) -> PdfUploadResponse:
        await self._can_answer(user)
        return await procurement_uploads.init_pdf()

    # ------------------------------------------------------------------
    # Предложение
    # ------------------------------------------------------------------
    @staticmethod
    def _custom_item(item: OfferItemInput, verified: dict[str, dict]) -> dict:
        """Своя позиция: цену называет компания, файлы уже сверены с бакетом (`verified` по адресу)."""
        if item.discount_kind == ValueKind.AMOUNT and item.discount_value > item.price_kopecks:
            raise HTTPException(status_code=422, detail=f"Скидка больше цены товара «{item.name}»")
        files = [verified[f.url] for f in item.files]
        return {
            "product_id": None,
            "name": item.name,  # для истории: по нему же узнаётся позиция между ревизиями
            "custom_name": item.name,
            "custom_description": item.description,
            "custom_files": [
                {k: f.get(k) for k in ("url", "thumbnail_url", "kind", "original_name", "size_bytes")} for f in files
            ],
            "price_kopecks": item.price_kopecks,
            "price_from": item.price_from,
            "discount_kind": item.discount_kind.value if item.discount_kind else None,
            "discount_value": item.discount_value,
        }

    async def _priced_items(self, company_id: int, body: OfferInput) -> list[dict]:
        ids = [i.product_id for i in body.items if not i.is_custom]
        found = {p["id"]: p for p in await self.repo.fetch_company_products(company_id, ids)}
        # Файлы всех своих позиций — одной сверкой, а не по позиции за раз.
        uploaded = [f for i in body.items if i.is_custom for f in i.files]
        verified = {f["url"]: f for f in await verify_uploaded(uploaded)} if uploaded else {}
        items = []
        for item in body.items:
            if item.is_custom:
                items.append(self._custom_item(item, verified))
                continue
            product = found.get(item.product_id)
            if product is None:
                raise HTTPException(status_code=422, detail="Товар не найден в вашем каталоге")
            if (
                not product["is_published"]
                or product.get("deleted_at") is not None
                or product.get("group_deleted_at") is not None
                or product.get("category_id") is None
            ):
                raise HTTPException(status_code=422, detail=f"Товар «{product['name']}» недоступен для предложения")
            price = product.get("price")
            if (
                price is not None
                and item.discount_kind == ValueKind.AMOUNT
                and item.discount_value > int(round(price * 100))
            ):
                raise HTTPException(status_code=422, detail=f"Скидка больше цены товара «{product['name']}»")
            items.append(
                {
                    "product_id": item.product_id,
                    "name": product["name"],  # только для истории: в строку предложения не пишется
                    # Цена каталога замораживается: дальше меняется только у компании в каталоге.
                    "price_kopecks": None if price is None else int(round(price * 100)),
                    "discount_kind": item.discount_kind.value if item.discount_kind else None,
                    "discount_value": item.discount_value,
                }
            )
        return items

    async def put_offer(self, user: dict, request_id: int, body: OfferInput) -> CompanyOfferResponse:
        company_id = await self._company_id(user)
        row = await self._visible(request_id, company_id)
        # Раньше проверки товаров: закрытой заявке незачем говорить про чужой товар.
        # RequestClosed ниже закрывает гонку с закрытием.
        if row["status"] != RequestStatus.OPEN:
            raise HTTPException(status_code=409, detail=CLOSED_DETAIL)
        if body.delivery_date is not None and body.delivery_date < datetime.now(ZoneInfo("Europe/Moscow")).date():
            raise HTTPException(status_code=422, detail="Выберите дату доставки не раньше сегодняшней")
        items = await self._priced_items(company_id, body)
        data = body.model_dump(exclude={"items"})
        data["terms"] = (body.terms or "").strip() or None
        if data["terms"]:
            # Новое поле заменяет три старых: в базе не остаётся двух версий условий.
            data["delivery_terms"] = data["service_terms"] = data["comment"] = None
        try:
            offer, prev_status = await self.repo.upsert_offer(request_id, company_id, data, items)
        except RequestClosed:
            raise HTTPException(status_code=409, detail=CLOSED_DETAIL) from None
        if self.notifier is not None:
            # Своей компании тоже: заявка ушла из «новых», число в меню и другие вкладки должны это увидеть.
            self.notifier.signal_users(request_id, "offer_updated", [user["id"]])
        if self.notifier is not None and offer["status"] != "rejected":
            if prev_status is None:
                spawn(self.notifier.notify_new_offer(offer["id"]))
            elif prev_status == "rejected":
                # Письмо и пуш как раньше (дизайнер отклонял, компания вернулась); в сокете это правка.
                spawn(self.notifier.notify_new_offer(offer["id"], reason="offer_updated"))
            elif offer.get("added_items"):
                # Компания дополнила ответ новыми товарами: дизайнеру письмо и пуш, не чаще раза в час.
                spawn(self.notifier.notify_new_offer(offer["id"], reason="offer_extended"))
            else:
                spawn(self.notifier.request_changed(request_id, "offer_updated", to="designer"))
        await record_user_activity(
            self.pool,
            action=ActivityAction.OFFER_SENT,
            entity_type=ActivityEntity.PROCUREMENT_OFFER,
            entity_id=offer["id"],
            company_id=company_id,
            metadata={
                "request_id": request_id,
                "items": len(items),
                "custom_items": sum(1 for i in items if i["product_id"] is None),
            },
        )
        saved = await self.repo.list_offer_items([offer["id"]])
        # Файлы убранных своих позиций: удалит только то, на что больше никто не ссылается.
        replaced = offer.pop("replaced_items", None) or []
        offer.pop("added_items", None)
        schedule_release(self.pool, *(custom_file_urls(replaced) - custom_file_urls(saved)))
        return _company_offer(offer, saved)

    async def withdraw_offer(self, user: dict, request_id: int) -> None:
        company_id = await self._company_id(user)
        await self._visible(request_id, company_id)
        own = await self.repo.get_company_offer(request_id, company_id)  # id нужен до удаления строки
        own_items = await self.repo.list_offer_items([own["id"]]) if own else []
        result = await self.repo.delete_offer(request_id, company_id)
        if result == "missing":
            raise HTTPException(status_code=404, detail="Предложение не найдено")
        if result == "closed":
            raise HTTPException(status_code=409, detail=CLOSED_DETAIL)
        if result == "accepted":
            raise HTTPException(status_code=409, detail="Дизайнер выбрал это предложение, снять его нельзя")
        schedule_release(self.pool, *custom_file_urls(own_items))
        if self.notifier is not None:
            self.notifier.signal_users(request_id, "offer_withdrawn", [user["id"]])
            spawn(self.notifier.request_changed(request_id, "offer_withdrawn", to="designer"))
        if own:
            await record_user_activity(
                self.pool,
                action=ActivityAction.OFFER_WITHDRAWN,
                entity_type=ActivityEntity.PROCUREMENT_OFFER,
                entity_id=own["id"],
                company_id=company_id,
                metadata={"request_id": request_id},
            )

    # ------------------------------------------------------------------
    # Обсуждение заявки (чат компании и дизайнера)
    # ------------------------------------------------------------------
    async def list_request_messages(
        self, user: dict, request_id: int,
        *,
        before_id: int | None = None,
        limit: int = THREAD_PAGE_DEFAULT,
        mark_read: bool = True,
    ) -> ProcurementMessageListResponse:
        company_id = await self._company_id(user)
        await self._visible(request_id, company_id)
        page = await self.repo.list_thread_messages(request_id, company_id, "company", before_id=before_id, limit=limit, mark_read=mark_read
        )
        return ProcurementMessageListResponse(
            request_id=request_id,
            company_id=company_id,
            messages=[ProcurementMessageResponse(**r) for r in page["messages"]],
            unread_count=page["unread_count"],
            has_more=page["has_more"],
            total=page["total"],
        )

    async def send_request_message(
        self, user: dict, request_id: int, body: ProcurementMessageCreate
    ) -> ProcurementMessageResponse:
        company_id = await self._company_id(user)
        await self._can_answer(user)
        await self._visible(request_id, company_id)
        if not await self.repo.request_chat_open(request_id):
            raise HTTPException(status_code=409, detail=CHAT_CLOSED_DETAIL)
        row = await self.repo.create_thread_message(
            request_id=request_id,
            company_id=company_id,
            sender_role="company",
            text=body.text,
            quote_text=body.quote_text,
            quote_sender=body.quote_sender,
            files=await verify_uploaded(body.files) if body.files else [],
        )
        if self.notifier is not None:
            self.notifier.signal_users(request_id, "message_from_company", [user["id"]])
            spawn(self.notifier.request_changed(request_id, "message_from_company", to="designer"))
        return ProcurementMessageResponse(**row)

    async def edit_request_message(
        self, user: dict, request_id: int, message_id: int, body: ProcurementMessageEdit
    ) -> ProcurementMessageResponse:
        """Правка своего сообщения. Как и отправка — только в открытой заявке."""
        company_id = await self._company_id(user)
        await self._visible(request_id, company_id)
        if not await self.repo.request_chat_open(request_id):
            raise HTTPException(409, detail=CHAT_CLOSED_DETAIL)
        row = await self.repo.edit_thread_message(message_id, request_id, company_id, "company", body.text)
        if row is None:
            raise HTTPException(status_code=404, detail="Сообщение не найдено")
        if self.notifier is not None:
            self.notifier.signal_users(request_id, "message_edited", [user["id"]])
            spawn(self.notifier.request_changed(request_id, "message_edited", to="designer"))
        return ProcurementMessageResponse(**row)

