"""Проекты комплектации, заявки и решения по предложениям со стороны дизайнера."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import asyncpg
from fastapi import HTTPException

from app.models.activity import ActivityAction, ActivityEntity
from app.models.procurement import (
    MAX_DB_ID,
    MAX_FILES_PER_PROJECT,
    MAX_REQUESTS_PER_PROJECT,
    THREAD_PAGE_DEFAULT,
    CategoryOption,
    ContactMode,
    DesignerNewCount,
    DesignerOfferItem,
    DesignerRequest,
    OfferCompany,
    OfferHistoryResponse,
    OfferResponse,
    ParsedRequest,
    ParseRequest,
    ParseResponse,
    ProcurementMessageCreate,
    ProcurementMessageEdit,
    ProcurementMessageListResponse,
    ProcurementMessageResponse,
    ProcurementThreadSummary,
    ProjectCreate,
    ProjectFileResponse,
    ProjectListItem,
    ProjectListResponse,
    ProjectResponse,
    ProjectUpdate,
    RequestContact,
    RequestInput,
    RequestsAdd,
    RequestSplit,
    RequestUpdate,
    ReviewRequest,
    ReviewResponse,
)
from app.models.users import UserType
from app.repositories.procurement import ProcurementRepository
from app.repositories.specialists import SpecialistRepository
from app.services.activity import record_user_activity
from app.services.procurement_categorizer import (
    RequestCategorizer,
    catalog_cache,
    category_options,
    parse_text,
    provisional_title,
    review_positions,
)
from app.services.procurement_notifications import WON_GRACE_SECONDS
from app.services.procurement_shared import CHAT_CLOSED_DETAIL, PILOT_DENIED_DETAIL, final_price, offer_item, spawn
from app.services.procurement_uploads import verify_uploaded
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger
from app.utils.procurement_pilot import specialist_allowed
from app.utils.procurement_revisions import (
    changes_count,
    history_entries,
    item_key,
    legacy_terms,
    previous_prices,
)

if TYPE_CHECKING:
    from app.services.procurement_notifications import ProcurementNotifier

logger = get_logger("services.procurement_designer")

ACCESS_DENIED_DETAIL = "Комплектация откроется после проверки профиля"
PROJECT_CLOSED_DETAIL = "Проект закрыт. Откройте его снова, чтобы менять"
_CONTACT_FIELDS = ("contact_mode", "client_name", "client_phone")
_REQUEST_FIELDS = ("budget_kopecks", "deadline")
_COUNT_FIELDS = (
    "unread_messages_count",
    "requests_with_offers_count",
    "requests_count",
    "open_requests_count",
    "opened_count",
    "selected_count",
    "responded_count",
    "companies_count",
    "offers_count",
    "new_offers_count",
)


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


def _file(row: dict) -> ProjectFileResponse:
    return ProjectFileResponse(**{k: row.get(k) for k in ProjectFileResponse.model_fields})


def _cover(files: list[dict]) -> str | None:
    """Первая готовая картинка: файлы уже в порядке показа."""
    for file in files:
        if file["kind"] == "image" and file["status"] == "ready":
            return file.get("thumbnail_url") or file["url"]
    return None


def _project_item(row: dict) -> ProjectListItem:
    fields = {k: row.get(k) for k in ProjectListItem.model_fields if k in row}
    summaries = row.get("request_summaries")
    # asyncpg отдаёт json строкой.
    fields["request_summaries"] = json.loads(summaries) if isinstance(summaries, str) else (summaries or [])
    return ProjectListItem(**fields | {name: int(row.get(name) or 0) for name in _COUNT_FIELDS})


def _accepted_item(row: dict) -> dict:
    """Товар снимка выбранного предложения: сделка не должна зависеть от каталога."""
    item = {
        "product_id": row.get("product_id"),
        "name": row["name"],
        "price_kopecks": row.get("price_kopecks"),
        "discount_kind": row.get("discount_kind"),
        "discount_value": row.get("discount_value"),
        "final_price_kopecks": final_price(
            row.get("price_kopecks"), row.get("discount_kind"), row.get("discount_value")
        ),
    }
    if row.get("product_id") is None:
        response = offer_item(row)
        item.update(
            kind="custom",
            description=response.description,
            price_from=response.price_from,
            image_url=response.image_url,
            files=[f.model_dump(mode="json") for f in response.files],
        )
    return item


def _offer(
    row: dict,
    items: list[dict],
    viewed_at: datetime | None,
    revisions: list[dict] | None = None,
    request_changed_at: datetime | None = None,
) -> OfferResponse:
    updated_at = row["updated_at"]
    is_new = row["status"] == "sent" and (viewed_at is None or updated_at > viewed_at)
    revisions = revisions or []
    previous = previous_prices(revisions)
    count = changes_count(revisions)
    accepted_at = row.get("accepted_at")
    accepted = row["status"] == "accepted"
    return OfferResponse(
        id=row["id"],
        company=OfferCompany(
            id=row["company_id"], name=row["name"], logo_url=row.get("logo_url"), slug=row.get("slug")
        ),
        status=row["status"],
        items=[DesignerOfferItem(**offer_item(i).model_dump(), previous=previous.get(item_key(i))) for i in items],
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
        updated_at=updated_at,
        is_new=is_new,
        is_changed=count > 0,
        changes_count=count,
        is_outdated=request_changed_at is not None and request_changed_at > updated_at,
        accepted_at=accepted_at if accepted else None,
        accepted_snapshot=row.get("accepted_snapshot") if accepted else None,
        changed_after_accept=accepted and accepted_at is not None and updated_at > accepted_at,
    )


class ProcurementDesignerService:
    def __init__(
        self,
        pool: asyncpg.Pool,
        repo: ProcurementRepository,
        specialists: SpecialistRepository,
        categorizer: RequestCategorizer,
        notifier: ProcurementNotifier | None = None,
    ):
        self.pool = pool
        self.repo = repo
        self.specialists = specialists
        self.categorizer = categorizer
        self.notifier = notifier

    # ------------------------------------------------------------------
    # Допуск и проверки
    # ------------------------------------------------------------------
    async def _specialist(self, user: dict) -> dict:
        if user.get("user_type") != UserType.SPECIALIST:
            raise HTTPException(status_code=403, detail="Раздел доступен специалистам")
        if not specialist_allowed(user.get("username")):
            raise HTTPException(status_code=403, detail=PILOT_DENIED_DETAIL)
        specialist = await self.specialists.get_by_user_id(user["id"])
        if not specialist or not specialist.get("is_verified"):
            raise HTTPException(status_code=403, detail=ACCESS_DENIED_DETAIL)
        # Мастера работают руками, раздел для дизайнеров: страницы закрыты и в кабинете.
        if specialist.get("role") == "master":
            raise HTTPException(status_code=403, detail="Раздел доступен дизайнерам")
        return specialist

    @staticmethod
    def _check_contact(mode: ContactMode | str, client_name: str | None, client_phone: str | None):
        if mode == ContactMode.CLIENT and (_blank(client_name) or _blank(client_phone)):
            raise HTTPException(status_code=422, detail="Для контакта «заказчик» укажите имя и телефон")

    async def _check_city(self, city_id: int | None) -> None:
        """Неизвестный id иначе упал бы внешним ключом; число вне int4 в запрос не попадает."""
        if city_id is None:
            return
        if not 1 <= city_id <= MAX_DB_ID or not await self.repo.city_exists(city_id):
            raise HTTPException(status_code=422, detail="Такого города нет в справочнике")

    async def _request_rows(self, requests: list[RequestInput]) -> list[dict]:
        _, valid_ids = await catalog_cache.get(self.pool)
        rows = []
        for request in requests:
            if request.category_id not in valid_ids:
                raise HTTPException(status_code=422, detail="Такой категории нет в каталоге")
            rows.append(
                request.model_dump(exclude_unset=True) | {"category_source": request.category_source or "designer"}
            )
        return rows

    async def _own_project(self, project_id: int, specialist: dict, conn=None) -> dict:
        project = await self.repo.get_project(project_id, specialist["id"], conn)
        if not project:
            raise HTTPException(status_code=404, detail="Проект не найден")
        return project

    async def _journal(
        self,
        user: dict,
        specialist: dict,
        action: ActivityAction,
        entity: ActivityEntity,
        entity_id: int,
        metadata: dict | None = None,
    ) -> None:
        """Событие про объект дизайнера; владелец — его карточка, не профиль актора."""
        await record_user_activity(
            self.pool,
            actor_user_id=user["id"],
            action=action,
            entity_type=entity,
            entity_id=entity_id,
            specialist_id=specialist["id"],
            metadata=metadata,
        )

    def _signal(self, request_id: int, reason: str, *, to: str = "all") -> None:
        """Сигнал сокету после коммита; сбой рассылки запрос не ломает."""
        if self.notifier is not None:
            spawn(self.notifier.request_changed(request_id, reason, to=to))

    def _dispatch_requests(self, requests: list[dict]) -> None:
        """Оповестить компании категорий опубликованных заявок — по 1 письму и 1 пушу на компанию."""
        self._dispatch_ids([row["id"] for row in requests])

    def _dispatch_ids(self, request_ids: list[int]) -> None:
        if self.notifier is None or not request_ids:
            return
        if len(request_ids) == 1:
            self._dispatch(request_ids[0])
        else:
            spawn(self.notifier.notify_new_requests(request_ids, signal_designer=False))

    def _dispatch(self, request_id: int) -> None:
        """Рассылка после действия дизайнера. Ему самому сигнала нет: ответ на его запрос уже
        несёт свежий проект, а сигнал вызвал бы лишний GET всего проекта."""
        if self.notifier is not None:
            spawn(self.notifier.notify_new_request(request_id, signal_designer=False))

    # ------------------------------------------------------------------
    # Разбор текста
    # ------------------------------------------------------------------
    async def parse(self, user: dict, body: ParseRequest) -> ParseResponse:
        """Текст дизайнера → заявки с категориями. Ничего не сохраняет."""
        await self._specialist(user)
        title, requests, recognized = await parse_text(self.pool, body.text)
        options = {o.id: o for o in await category_options.get(self.pool)}
        parsed = []
        for request in requests:
            option = options.get(request["category_id"])
            parsed.append(
                ParsedRequest(
                    text=request["text"],
                    category_id=option.id if option else None,
                    category_name=option.name if option else None,
                    companies_count=option.companies_count if option else None,
                )
            )
        return ParseResponse(title=title, recognized=recognized, requests=parsed)

    async def review(self, user: dict, body: ReviewRequest) -> ReviewResponse:
        await self._specialist(user)
        try:
            requests = await review_positions(self.pool, [p.model_dump() for p in body.requests])
        except Exception as exc:
            logger.warning("Комплектация: проверка списка не удалась", exc_info=True)
            raise HTTPException(status_code=503, detail="Не удалось проверить список. Попробуйте ещё раз") from exc
        options = {o.id: o for o in await category_options.get(self.pool)}
        return ReviewResponse(
            requests=[
                ParsedRequest(
                    text=p["text"],
                    category_id=option.id if (option := options.get(p["category_id"])) else None,
                    category_name=option.name if option else None,
                    companies_count=option.companies_count if option else None,
                )
                for p in requests
            ]
        )

    # ------------------------------------------------------------------
    # Проект
    # ------------------------------------------------------------------
    async def _request_response(self, row: dict, reach: int, touch: bool) -> DesignerRequest:
        request_id = row["id"]
        offer_rows = await self.repo.list_offers_for_request(request_id)
        by_offer: dict[int, list[dict]] = {}
        for item in await self.repo.list_offer_items([o["id"] for o in offer_rows]):
            by_offer.setdefault(item["offer_id"], []).append(item)
        by_company: dict[int, list[dict]] = {}
        if offer_rows:
            for revision in await self.repo.list_offer_revisions(request_id):
                by_company.setdefault(revision["company_id"], []).append(revision)
        offers = [
            _offer(
                o,
                by_offer.get(o["id"], []),
                row.get("viewed_at"),
                by_company.get(o["company_id"]),
                row.get("content_updated_at"),
            )
            for o in offer_rows
        ]
        if touch and offer_rows:
            await self.repo.touch_viewed(request_id, max(o["updated_at"] for o in offer_rows))
        return DesignerRequest(
            **(row | {"category_id": row.get("live_category_id")}),
            is_closed=row["status"] != "open",
            is_replaced=row.get("replaced_at") is not None,
            offers=offers,
            offers_count=sum(o.status != "rejected" for o in offers),
            opened_count=await self.repo.count_request_views(request_id),
            companies_count=reach,
        )

    async def _project_response(self, project: dict, specialist: dict, *, touch: bool = False) -> ProjectResponse:
        files = await self.repo.list_files(project["id"])
        rows = await self.repo.list_project_requests(project["id"])
        reach = await self.repo.count_request_companies([r["id"] for r in rows if r["status"] == "open"])
        requests = [await self._request_response(r, reach.get(r["id"], 0), touch) for r in rows]
        active_requests = [r for r in requests if not r.is_replaced]
        companies = await self.repo.project_reach([project["id"]])
        if project["contact_mode"] == ContactMode.DESIGNER:
            contact = RequestContact(
                mode=ContactMode.DESIGNER,
                name=specialist["full_name"],
                phone=project.get("designer_phone") or specialist.get("phone_number"),
                specialist_id=specialist["id"],
            )
        else:
            contact = RequestContact(
                mode=ContactMode.CLIENT, name=project.get("client_name") or None, phone=project.get("client_phone")
            )
        return ProjectResponse(
            id=project["id"],
            title=project["title"],
            status=project["status"],
            city_id=project.get("city_id"),
            city_name=project.get("city_name"),
            budget_kopecks=project.get("budget_kopecks"),
            deadline=project.get("deadline"),
            cover_url=_cover(files),
            files_count=sum(f["status"] == "ready" for f in files),
            requests_count=len(active_requests),
            open_requests_count=sum(not r.is_closed for r in requests),
            offers_count=sum(r.offers_count for r in active_requests),
            new_offers_count=sum(o.is_new for r in active_requests for o in r.offers),
            selected_count=sum(o.status == "accepted" for r in active_requests for o in r.offers),
            opened_count=await self.repo.count_project_views(project["id"]),
            responded_count=len({o.company.id for r in active_requests for o in r.offers}),
            companies_count=companies.get(project["id"], 0),
            request_previews=[r.text for r in active_requests[:3]],
            requests_with_offers_count=sum(r.offers_count > 0 for r in active_requests),
            created_at=project["created_at"],
            updated_at=project["updated_at"],
            client_note=project.get("client_note"),
            designer_phone=project.get("designer_phone"),
            contact_mode=project["contact_mode"],
            client_name=project.get("client_name"),
            client_phone=project.get("client_phone"),
            contact=contact,
            files=[_file(f) for f in files],
            requests=requests,
        )

    async def _fresh(self, project_id: int, specialist: dict) -> ProjectResponse:
        return await self._project_response(await self._own_project(project_id, specialist), specialist)

    async def list_projects(
        self, user: dict, status: str, offset: int, limit: int, q: str | None = None
    ) -> ProjectListResponse:
        specialist = await self._specialist(user)
        rows, total = await self.repo.list_projects(specialist["id"], str(status), offset, limit, q)
        return ProjectListResponse(items=[_project_item(r) for r in rows], total=total, offset=offset, limit=limit)

    async def new_count(self, user: dict) -> DesignerNewCount:
        specialist = await self._specialist(user)
        return DesignerNewCount(count=await self.repo.count_new_offers_for_specialist(specialist["id"]))

    async def categories(self, user: dict) -> list[CategoryOption]:
        await self._specialist(user)
        return await category_options.get(self.pool)

    async def create_project(self, user: dict, body: ProjectCreate) -> ProjectResponse:
        """Проект с заявками и файлами одной транзакцией: «Отправить» — одна кнопка."""
        specialist = await self._specialist(user)
        key = body.idempotency_key
        if key is not None:
            existing_id = await self.repo.get_project_id_by_key(specialist["id"], key)
            if existing_id is not None:
                return await self._fresh(existing_id, specialist)
        self._check_contact(body.contact_mode, body.client_name, body.client_phone)
        await self._check_city(body.city_id)
        requests = await self._request_rows(body.requests)
        # Файлы загружены заранее; сверка с бакетом до транзакции — HEAD не держит блокировку.
        file_rows = await verify_uploaded(body.files) if body.files else []
        title = (body.title or "").strip() or provisional_title(requests[0]["text"])
        data = body.model_dump(exclude={"requests", "files"}) | {
            "title": title,
            "initial_requests": [request.model_dump(mode="json") for request in body.requests],
            "designer_phone": body.designer_phone or None,
        }
        async with self.pool.acquire() as conn, conn.transaction():
            project = await self.repo.create_project(specialist["id"], data, conn)
            if project is not None:
                created = await self._create_requests(project["id"], requests, conn)
                if file_rows:
                    await self.repo.attach_files(
                        project["id"], None, file_rows, max_files=MAX_FILES_PER_PROJECT, conn=conn
                    )
        if project is None:
            existing_id = await self.repo.get_project_id_by_key(specialist["id"], key) if key else None
            if existing_id is None:
                raise HTTPException(status_code=409, detail="Не удалось повторить создание проекта")
            return await self._fresh(existing_id, specialist)
        await self._journal(
            user,
            specialist,
            ActivityAction.CREATED,
            ActivityEntity.PROCUREMENT_PROJECT,
            project["id"],
            {"status": project.get("status"), "requests_count": len(requests)},
        )
        self._dispatch_requests(created)
        return await self._fresh(project["id"], specialist)

    async def get_project(self, user: dict, project_id: int) -> ProjectResponse:
        specialist = await self._specialist(user)
        project = await self._own_project(project_id, specialist)
        return await self._project_response(project, specialist, touch=True)

    async def project_id_by_request(self, user: dict, request_id: int) -> int:
        """Проект по id его заявки: старые ссылки из писем вели на экран заявки."""
        specialist = await self._specialist(user)
        project_id = await self.repo.get_request_project_id(request_id, specialist["id"])
        if project_id is None:
            raise HTTPException(status_code=404, detail="Проект не найден")
        return project_id

    async def update_project(self, user: dict, project_id: int, body: ProjectUpdate) -> ProjectResponse:
        specialist = await self._specialist(user)
        project = await self._own_project(project_id, specialist)
        fields = body.model_dump(exclude_unset=True)
        if "city_id" in fields and fields["city_id"] is None:
            raise HTTPException(status_code=422, detail="Укажите город проекта")
        if "designer_phone" in fields:
            fields["designer_phone"] = fields["designer_phone"] or None
        # title и contact_mode в базе NOT NULL: явный null означает «не менять».
        for name in ("title", "contact_mode"):
            if fields.get(name) is None:
                fields.pop(name, None)
        if any(name in fields for name in _CONTACT_FIELDS):
            merged = {name: fields.get(name, project.get(name)) for name in _CONTACT_FIELDS}
            self._check_contact(merged["contact_mode"], merged["client_name"], merged["client_phone"])
        city_changed = "city_id" in fields and fields["city_id"] != project.get("city_id")
        await self._check_city(fields.get("city_id"))
        if not await self.repo.update_project(project_id, specialist["id"], fields):
            raise HTTPException(status_code=404, detail="Проект не найден")
        await self._journal(
            user,
            specialist,
            ActivityAction.UPDATED,
            ActivityEntity.PROCUREMENT_PROJECT,
            project_id,
            build_changes(fields, entity=ActivityEntity.PROCUREMENT_PROJECT, before=project),
        )
        if set(fields) & {"city_id", "deadline", "budget_kopecks", "designer_phone"}:
            rows = await self.repo.list_project_requests(project_id)
            for row in rows:
                self._signal(row["id"], "request_updated", to="audience")
            if city_changed and project.get("status") == "active":
                self._dispatch_requests([row for row in rows if row["status"] == "open"])
        return await self._fresh(project_id, specialist)

    async def _set_archived(self, user: dict, project_id: int, archived: bool) -> ProjectResponse:
        specialist = await self._specialist(user)
        target = "archived" if archived else "active"
        async with self.pool.acquire() as conn, conn.transaction():
            status = await self.repo.lock_project_status(project_id, specialist["id"], conn)
            if status is None:
                raise HTTPException(404, "Проект не найден")
            if status == target:
                raise HTTPException(409, "Статус проекта уже изменён")
            await self.repo.set_project_status(project_id, specialist["id"], target, conn)
            changed = await self.repo.set_requests_archived(project_id, archived, conn)
        for request_id in changed:
            self._signal(request_id, "request_closed" if archived else "request_updated", to="audience")
        if not archived:
            self._dispatch_ids(changed)
        await self._journal(
            user,
            specialist,
            ActivityAction.UPDATED,
            ActivityEntity.PROCUREMENT_PROJECT,
            project_id,
            {"changes": {"status": [status, target]}},
        )
        return await self._fresh(project_id, specialist)

    async def close_project(self, user: dict, project_id: int) -> ProjectResponse:
        return await self._set_archived(user, project_id, True)

    async def reopen_project(self, user: dict, project_id: int) -> ProjectResponse:
        return await self._set_archived(user, project_id, False)

    async def delete_project(self, user: dict, project_id: int) -> None:
        specialist = await self._specialist(user)
        await self._own_project(project_id, specialist)
        async with self.pool.acquire() as conn, conn.transaction():
            if not await self.repo.soft_delete_project(project_id, specialist["id"], conn):
                raise HTTPException(status_code=404, detail="Проект не найден")
            cancelled = await self.repo.cancel_project_requests(project_id, conn)
        for request_id in cancelled:
            self._signal(request_id, "request_cancelled", to="audience")
        await self._journal(user, specialist, ActivityAction.DELETED, ActivityEntity.PROCUREMENT_PROJECT, project_id)

    # ------------------------------------------------------------------
    # Заявки
    # ------------------------------------------------------------------
    async def _create_requests(self, project_id: int, rows: list[dict], conn) -> list[dict]:
        existing = await self.repo.list_project_requests(project_id, conn)
        if sum(not r.get("replaced_at") for r in existing) + len(rows) > MAX_REQUESTS_PER_PROJECT:
            raise HTTPException(422, "В проекте слишком много заявок")
        return [await self.repo.create_request(project_id, row, conn) for row in rows]

    async def _lock_active(self, project_id: int, specialist: dict, conn) -> None:
        status = await self.repo.lock_project_status(project_id, specialist["id"], conn)
        if status is None:
            raise HTTPException(404, "Проект не найден")
        if status != "active":
            raise HTTPException(409, PROJECT_CLOSED_DETAIL)

    async def _locked_request(self, request_id: int, specialist: dict, conn) -> dict:
        project_id = await self.repo.get_request_project_id(request_id, specialist["id"], conn)
        if project_id is None:
            raise HTTPException(404, "Заявка не найдена")
        await self._lock_active(project_id, specialist, conn)
        row = await self.repo.lock_request(request_id, project_id, conn)
        if not row:
            raise HTTPException(404, "Заявка не найдена")
        if row.get("replaced_at"):
            raise HTTPException(409, "Заявка уже разделена")
        return row

    async def add_requests(self, user: dict, project_id: int, body: RequestsAdd) -> ProjectResponse:
        specialist = await self._specialist(user)
        rows = await self._request_rows(body.requests)
        async with self.pool.acquire() as conn, conn.transaction():
            await self._lock_active(project_id, specialist, conn)
            created = await self._create_requests(project_id, rows, conn)
        await self._journal(
            user,
            specialist,
            ActivityAction.UPDATED,
            ActivityEntity.PROCUREMENT_PROJECT,
            project_id,
            {"requests_added": len(created)},
        )
        self._dispatch_requests(created)
        return await self._fresh(project_id, specialist)

    async def split_request(self, user: dict, request_id: int, body: RequestSplit) -> ProjectResponse:
        specialist = await self._specialist(user)
        rows = await self._request_rows(body.requests)
        async with self.pool.acquire() as conn, conn.transaction():
            original = await self._locked_request(request_id, specialist, conn)
            if not await self.repo.replace_request(request_id, body.expected_updated_at, conn):
                raise HTTPException(409, "Заявка изменилась. Обновите проект и повторите разделение")
            created = await self._create_requests(original["project_id"], rows, conn)
            await self.repo.inherit_notified(request_id, [r["id"] for r in created], conn)
        await self._journal(
            user,
            specialist,
            ActivityAction.UPDATED,
            ActivityEntity.PROCUREMENT_REQUEST,
            request_id,
            {"replacement_ids": [r["id"] for r in created]},
        )
        self._signal(request_id, "request_closed", to="audience")
        self._dispatch_requests(created)
        return await self._fresh(original["project_id"], specialist)

    async def update_request(self, user: dict, request_id: int, body: RequestUpdate) -> ProjectResponse:
        specialist = await self._specialist(user)
        fields = body.model_dump(exclude_unset=True)
        closed = fields.pop("closed", None)
        if fields.get("category_id") is not None:
            _, valid = await catalog_cache.get(self.pool)
            if fields["category_id"] not in valid:
                raise HTTPException(422, "Такой категории нет в каталоге")
            fields["category_source"] = "designer"
        else:
            fields.pop("category_id", None)
        if fields.get("text") is not None:
            fields["title"] = provisional_title(fields["text"])
        else:
            fields.pop("text", None)
        async with self.pool.acquire() as conn, conn.transaction():
            row = await self._locked_request(request_id, specialist, conn)
            if row["status"] != "open" and closed is not False:
                raise HTTPException(409, "Заявка закрыта")
            retry_category = (
                closed is not True
                and fields.get("category_id") is None
                and bool(fields.get("text"))
                and row["category_source"] == "failed"
            )
            if retry_category:
                fields.update(category_source="pending", category_attempts=0)
            if fields:
                await self.repo.update_request(request_id, fields, conn)
            if closed is True:
                await self.repo.close_request(request_id, conn)
            elif closed is False:
                await self.repo.reopen_request(request_id, conn)
        if fields.get("category_id") is not None:
            await self._journal(
                user,
                specialist,
                ActivityAction.CATEGORY_SET,
                ActivityEntity.PROCUREMENT_REQUEST,
                request_id,
                {"category_id": fields["category_id"], "source": "designer"},
            )
        category_changed = (
            fields.get("category_id") is not None
            and fields["category_id"] != row.get("category_id")
        )
        reopened = closed is False
        signal_to = "audience" if (closed is not None or category_changed) else "companies"
        self._signal(request_id, "request_closed" if closed else "request_updated", to=signal_to)
        if retry_category:
            self.categorizer.schedule(request_id)
        elif (category_changed or reopened) and not closed:
            self._dispatch(request_id)
        return await self._fresh(row["project_id"], specialist)

    async def delete_request(self, user: dict, request_id: int) -> ProjectResponse:
        specialist = await self._specialist(user)
        async with self.pool.acquire() as conn, conn.transaction():
            row = await self._locked_request(request_id, specialist, conn)
            if await self.repo.request_has_offers(request_id, conn):
                raise HTTPException(409, "По заявке уже есть предложения. Заявку можно закрыть")
            requests = await self.repo.list_project_requests(row["project_id"], conn)
            if sum(not r.get("replaced_at") for r in requests) <= 1:
                raise HTTPException(409, "В проекте должна остаться хотя бы одна заявка")
            recipients = await self.repo.list_request_watchers(request_id, conn)
            await self.repo.delete_request(request_id, conn)
        if self.notifier is not None:
            self.notifier.signal_users(request_id, "request_cancelled", recipients["notified_user_ids"])
        return await self._fresh(row["project_id"], specialist)

    async def _own_offer(self, offer_id: int, specialist: dict) -> dict:
        offer = await self.repo.get_offer_for_designer(offer_id, specialist["id"])
        if not offer:
            raise HTTPException(status_code=404, detail="Предложение не найдено")
        return offer

    async def offer_history(self, user: dict, offer_id: int) -> OfferHistoryResponse:
        """Все изменения предложения, в том числе сделанные до снятия и повторной отправки."""
        specialist = await self._specialist(user)
        offer = await self._own_offer(offer_id, specialist)
        revisions = await self.repo.list_offer_revisions(offer["request_id"], offer["company_id"])
        return OfferHistoryResponse(offer_id=offer_id, revisions=history_entries(revisions))

    async def _journal_offer(self, user: dict, specialist: dict, action: ActivityAction, offer: dict) -> None:
        """Предложение принадлежит компании, проект под ним — дизайнеру: событие в истории обоих."""
        await record_user_activity(
            self.pool,
            actor_user_id=user["id"],
            action=action,
            entity_type=ActivityEntity.PROCUREMENT_OFFER,
            entity_id=offer["id"],
            company_id=offer["company_id"],
            specialist_id=specialist["id"],
            metadata={"request_id": offer["request_id"]},
        )

    async def _set_status(self, user: dict, offer_id: int, status: str) -> ProjectResponse:
        specialist = await self._specialist(user)
        offer = await self._own_offer(offer_id, specialist)
        if not await self.repo.set_offer_status(offer_id, status):
            if offer["status"] == "accepted":
                raise HTTPException(status_code=409, detail="Предложение выбрано. Сначала снимите выбор")
            raise HTTPException(status_code=409, detail=PROJECT_CLOSED_DETAIL)
        if status == "rejected":
            # Возврат отклонённого (status="sent") в журнал не идёт: решения о нём нет.
            await self._journal_offer(user, specialist, ActivityAction.OFFER_REJECTED, offer)
        # Решение об отказе видно только дизайнеру.
        self._signal(offer["request_id"], "offer_status_changed", to="designer")
        return await self._fresh(offer["project_id"], specialist)

    async def reject_offer(self, user: dict, offer_id: int) -> ProjectResponse:
        return await self._set_status(user, offer_id, "rejected")

    async def unreject_offer(self, user: dict, offer_id: int) -> ProjectResponse:
        return await self._set_status(user, offer_id, "sent")

    async def accept_offer(self, user: dict, offer_id: int) -> ProjectResponse:
        """Выбрать предложение целиком. Проект остаётся открытым: выбрать можно несколько компаний по одной заявке."""
        specialist = await self._specialist(user)
        offer = await self._own_offer(offer_id, specialist)
        request_id = offer["request_id"]

        items = await self.repo.list_offer_items([offer_id])
        snapshot = {
            "accepted_at": datetime.now(UTC).isoformat(),
            "company": {"id": offer["company_id"], "name": offer["company_name"]},
            "terms": legacy_terms(offer),
            "delivery_date": delivery_date.isoformat() if (delivery_date := offer.get("delivery_date")) else None,
            "manager_name": offer["manager_name"],
            "manager_phone": offer["manager_phone"],
            "reward_kind": offer.get("reward_kind"),
            "reward_value": offer.get("reward_value"),
            "items": [_accepted_item(i) for i in items],
        }

        # Снимок собран из прочитанного: выбираем только то же самое предложение.
        outcome = await self.repo.accept_offer(offer_id, request_id, snapshot, offer["updated_at"])
        if outcome == "closed":
            raise HTTPException(status_code=409, detail=PROJECT_CLOSED_DETAIL)
        if outcome == "rejected":
            raise HTTPException(status_code=409, detail="Сначала верните предложение")
        if outcome == "changed":
            raise HTTPException(status_code=409, detail="Предложение обновилось, посмотрите его ещё раз")
        if outcome == "already":
            raise HTTPException(status_code=409, detail="Предложение уже выбрано")
        if outcome != "accepted":
            raise HTTPException(status_code=404, detail="Предложение не найдено")

        if self.notifier is not None:
            spawn(self.notifier.notify_won(offer_id, grace=WON_GRACE_SECONDS))
        await self._journal_offer(user, specialist, ActivityAction.OFFER_ACCEPTED, offer)
        return await self._fresh(offer["project_id"], specialist)

    async def unaccept_offer(self, user: dict, offer_id: int) -> ProjectResponse:
        """Снять выбор: предложение снова обычное. Компании — только сигнал, без письма."""
        specialist = await self._specialist(user)
        offer = await self._own_offer(offer_id, specialist)
        if not await self.repo.unaccept_offer(offer_id):
            if offer["status"] != "accepted":
                raise HTTPException(status_code=409, detail="Предложение не выбрано")
            raise HTTPException(status_code=409, detail=PROJECT_CLOSED_DETAIL)
        if self.notifier is not None:
            # Своя причина: плашка компании снимает «Вас выбрали», если та ещё на экране.
            self.notifier.signal_users(offer["request_id"], "offer_unaccepted", [offer["company_owner_user_id"]])
            self._signal(offer["request_id"], "offer_status_changed", to="designer")
        return await self._fresh(offer["project_id"], specialist)

    # ------------------------------------------------------------------
    # Обсуждение заявки (чат дизайнера и компании)
    # ------------------------------------------------------------------
    async def list_project_threads(
        self, user: dict, project_id: int
    ) -> list[ProcurementThreadSummary]:
        specialist = await self._specialist(user)
        await self._own_project(project_id, specialist)
        rows = await self.repo.list_project_threads(project_id)
        return [ProcurementThreadSummary(**r) for r in rows]

    async def list_request_messages(
        self, user: dict, request_id: int, company_id: int,
        *,
        before_id: int | None = None,
        limit: int = THREAD_PAGE_DEFAULT,
    ) -> ProcurementMessageListResponse:
        specialist = await self._specialist(user)
        project_id = await self.repo.get_request_project_id(request_id, specialist["id"])
        if project_id is None:
            raise HTTPException(status_code=404, detail="Заявка не найдена")
        page = await self.repo.list_thread_messages(request_id, company_id, "designer", before_id=before_id, limit=limit
        )
        return ProcurementMessageListResponse(
            request_id=request_id,
            company_id=company_id,
            messages=[ProcurementMessageResponse(**r) for r in page["messages"]],
            unread_count=0,
            has_more=page["has_more"],
            total=page["total"],
        )

    async def send_request_message(
        self, user: dict, request_id: int, company_id: int, body: ProcurementMessageCreate
    ) -> ProcurementMessageResponse:
        specialist = await self._specialist(user)
        project_id = await self.repo.get_request_project_id(request_id, specialist["id"])
        if project_id is None:
            raise HTTPException(status_code=404, detail="Заявка не найдена")
        if not await self.repo.request_chat_open(request_id):
            raise HTTPException(status_code=409, detail=CHAT_CLOSED_DETAIL)
        row = await self.repo.create_thread_message(
            request_id=request_id,
            company_id=company_id,
            sender_role="designer",
            text=body.text,
            quote_text=body.quote_text,
            quote_sender=body.quote_sender,
            files=await verify_uploaded(body.files) if body.files else [],
        )
        if self.notifier is not None:
            owner_id = await self.repo.get_company_owner_user_id(company_id)
            if owner_id is not None:
                self.notifier.signal_users(request_id, "message_from_designer", [owner_id])
            self._signal(request_id, "message_from_designer", to="designer")
        return ProcurementMessageResponse(**row)

    async def edit_request_message(
        self, user: dict, request_id: int, company_id: int, message_id: int, body: ProcurementMessageEdit
    ) -> ProcurementMessageResponse:
        """Правка своего сообщения. Как и отправка — только в открытой заявке."""
        specialist = await self._specialist(user)
        project_id = await self.repo.get_request_project_id(request_id, specialist["id"])
        if project_id is None:
            raise HTTPException(status_code=404, detail="Заявка не найдена")
        if not await self.repo.request_chat_open(request_id):
            raise HTTPException(409, detail=CHAT_CLOSED_DETAIL)
        row = await self.repo.edit_thread_message(message_id, request_id, company_id, "designer", body.text)
        if row is None:
            raise HTTPException(status_code=404, detail="Сообщение не найдено")
        if self.notifier is not None:
            # Своя причина, не `message_from_*`: правка перечитывает экран собеседника, но не
            # объявляется ему как новое сообщение.
            owner_id = await self.repo.get_company_owner_user_id(company_id)
            if owner_id is not None:
                self.notifier.signal_users(request_id, "message_edited", [owner_id])
            self._signal(request_id, "message_edited", to="designer")
        return ProcurementMessageResponse(**row)

