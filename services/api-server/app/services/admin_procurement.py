"""Комплектация в админке: кто из дизайнеров создаёт заявки и какие компании отвечают.

**Раздел только читает.** Заявку ведёт дизайнер, предложение — компания; у каждого
их действия есть автор, уведомления и журнал. Админской правки здесь нет вовсе.

Карточка заявки собирается из тех же запросов и той же функции `_offer`, что у
дизайнера: одно предложение не должно выглядеть в кабинете и в админке по-разному.
"""

from fastapi import HTTPException

from app.config import settings
from app.models.admin_procurement import (
    AdminEmailProblem,
    AdminProcurementDesigner,
    AdminProcurementProject,
    AdminProcurementProjectList,
    AdminProcurementProjectRow,
    AdminProcurementRequest,
    AdminProcurementRequestList,
    AdminProcurementRequestRow,
    AdminRequestRecipient,
)
from app.models.procurement import OfferHistoryResponse, ProjectFileResponse
from app.repositories.admin_procurement import AdminProcurementRepository
from app.repositories.email_bounces import EmailBouncesRepository
from app.repositories.procurement import ProcurementRepository
from app.services.procurement_designer import _offer
from app.utils.dsn import bounce_reason
from app.utils.procurement_revisions import history_entries


def _designer(row: dict) -> AdminProcurementDesigner:
    return AdminProcurementDesigner(
        id=row["specialist_id"],
        name=row["designer_name"],
        phone=row.get("designer_phone"),
        avatar_url=row.get("designer_avatar_url"),
    )


def _file(row: dict) -> ProjectFileResponse:
    return ProjectFileResponse(**{k: row.get(k) for k in ProjectFileResponse.model_fields})


def _request_row(row: dict) -> AdminProcurementRequestRow:
    return AdminProcurementRequestRow(
        id=row["id"],
        project_id=row["project_id"],
        title=row["title"],
        status=row["status"],
        category_name=row.get("category_name"),
        designer=_designer(row),
        offers_count=row["offers_count"],
        accepted_company_name=row.get("accepted_company_name"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _email_problem(row: dict) -> AdminEmailProblem:
    return AdminEmailProblem(
        user_id=row["user_id"],
        user_type=row["user_type"],
        company_id=row.get("company_id"),
        specialist_id=row.get("specialist_id"),
        name=row.get("company_name") or row.get("specialist_name") or f"Аккаунт #{row['user_id']}",
        address=row["recipient"],
        reason=bounce_reason(row.get("status"), row.get("diagnostic")),
        diagnostic=row.get("diagnostic"),
        bounced_at=row["bounced_at"],
        bounces_count=row["bounces_count"],
        dismissed_at=row.get("dismissed_at"),
    )


class AdminProcurementService:
    def __init__(
        self,
        admin_repo: AdminProcurementRepository,
        repo: ProcurementRepository,
        bounces: EmailBouncesRepository | None = None,
    ):
        self.admin_repo = admin_repo
        self.repo = repo
        self.bounces = bounces

    async def email_problems(self) -> list[AdminEmailProblem]:
        if self.bounces is None:
            return []
        return [_email_problem(r) for r in await self.bounces.list_problems(settings.BOUNCE_PROBLEM_DAYS)]

    async def list_requests(
        self, *, q: str | None, status: str | None, offset: int, limit: int
    ) -> AdminProcurementRequestList:
        rows, total = await self.admin_repo.list_requests(q=q, status=status, offset=offset, limit=limit)
        return AdminProcurementRequestList(
            items=[_request_row(r) for r in rows], total=total, offset=offset, limit=limit
        )

    async def get_request(self, request_id: int) -> AdminProcurementRequest:
        row = await self.admin_repo.get_request(request_id)
        if not row:
            raise HTTPException(status_code=404, detail="Заявка не найдена")

        offer_rows = await self.repo.list_offers_for_request(request_id)
        by_offer: dict[int, list[dict]] = {}
        for item in await self.repo.list_offer_items([o["id"] for o in offer_rows]):
            by_offer.setdefault(item["offer_id"], []).append(item)
        by_company: dict[int, list[dict]] = {}
        for revision in await self.repo.list_offer_revisions(request_id) if offer_rows else []:
            by_company.setdefault(revision["company_id"], []).append(revision)
        offers = [
            _offer(o, by_offer.get(o["id"], []), None, by_company.get(o["company_id"]))
            for o in offer_rows
        ]

        companies_count = None
        if row["status"] == "open" and row.get("live_category_id") is not None:
            companies_count = (await self.repo.count_request_companies([request_id])).get(request_id, 0)

        recipients = [AdminRequestRecipient(**r) for r in await self.admin_repo.list_request_recipients(request_id)]

        return AdminProcurementRequest(
            **_request_row(row).model_dump(),
            recipients=recipients,
            text=row["text"],
            budget_kopecks=row.get("budget_kopecks"),
            deadline=row.get("deadline"),
            category_source=row["category_source"],
            city_name=row.get("city_name"),
            project_status=row["project_status"],
            companies_count=companies_count,
            closed_at=row.get("closed_at"),
            project_files=[_file(f) for f in await self.repo.list_files(row["project_id"], ready_only=True)],
            offers=offers,
        )

    async def offer_history(self, offer_id: int) -> OfferHistoryResponse:
        offer = await self.admin_repo.get_offer(offer_id)
        if not offer:
            raise HTTPException(status_code=404, detail="Предложение не найдено")
        revisions = await self.repo.list_offer_revisions(offer["request_id"], offer["company_id"])
        return OfferHistoryResponse(offer_id=offer_id, revisions=history_entries(revisions))

    async def list_projects(
        self, *, q: str | None, status: str | None, offset: int, limit: int
    ) -> AdminProcurementProjectList:
        rows, total = await self.admin_repo.list_projects(q=q, status=status, offset=offset, limit=limit)
        return AdminProcurementProjectList(
            items=[
                AdminProcurementProjectRow(
                    id=r["id"],
                    status=r["status"],
                    city_name=r.get("city_name"),
                    designer=_designer(r),
                    requests_count=r["requests_count"],
                    open_requests_count=r["open_requests_count"],
                    offers_count=r["offers_count"],
                    created_at=r["created_at"],
                    updated_at=r["updated_at"],
                )
                for r in rows
            ],
            total=total,
            offset=offset,
            limit=limit,
        )

    async def get_project(self, project_id: int) -> AdminProcurementProject:
        row = await self.admin_repo.get_project(project_id)
        if not row:
            raise HTTPException(status_code=404, detail="Проект не найден")
        requests, _ = await self.admin_repo.list_requests(project_id=project_id)
        return AdminProcurementProject(
            id=row["id"],
            status=row["status"],
            city_name=row.get("city_name"),
            designer=_designer(row),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            files=[_file(f) for f in await self.repo.list_files(project_id, ready_only=True)],
            requests=[_request_row(r) for r in requests],
        )
