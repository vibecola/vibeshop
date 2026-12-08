"""Комплектация: то, что нужно обеим сторонам, дизайнеру и компании."""

from __future__ import annotations

import asyncio

from fastapi import HTTPException

from app.exceptions import CompanyNotFound
from app.models.procurement import FileKind, OfferItemFile, OfferItemKind, OfferItemResponse
from app.models.users import UserType
from app.repositories.companies import CompanyRepository
from app.utils.logging import get_logger
from app.utils.procurement_pilot import company_allowed
from app.utils.procurement_revisions import final_price

# Закрытая заявка — разговор окончен: о ней больше нечего уточнять, а ссылка из плашки или
# пуша вела бы компанию в «Заявка не найдена». Обе стороны получают это одним текстом.
CHAT_CLOSED_DETAIL = "Заявка закрыта, обсуждение завершено"

__all__ = [
    "PILOT_DENIED_DETAIL",
    "custom_file_urls",
    "final_price",
    "offer_item",
    "resolve_company_id",
    "spawn",
]

PILOT_DENIED_DETAIL = "Раздел пока открыт не всем"

logger = get_logger("services.procurement_shared")


async def resolve_company_id(user: dict, companies: CompanyRepository) -> int:
    """Компания, от имени которой работает кабинет, или 403."""
    if user.get("user_type") != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Раздел доступен компаниям")
    if user.get("company_id") is not None:
        company_id = int(user["company_id"])
    else:
        # Сессия после регистрации не несёт company_id до первого refresh.
        try:
            company_id = int(await companies.get_id_by_user_id(user["id"]))
        except CompanyNotFound:
            raise HTTPException(status_code=403, detail="Раздел доступен компаниям") from None
    if not company_allowed(company_id):
        raise HTTPException(status_code=403, detail=PILOT_DENIED_DETAIL)
    return company_id

# asyncio держит только слабые ссылки на задачи — держим свои.
_TASKS: set[asyncio.Task] = set()


def spawn(coro) -> None:
    """Фоновая задача без ожидания: сбой рассылки не должен ломать запрос."""

    async def _guarded():
        try:
            await coro
        except Exception:
            logger.exception("Комплектация: сбой рассылки")

    task = asyncio.create_task(_guarded())
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def custom_files(row: dict) -> list[dict]:
    """Файлы своей позиции из строки; у товара каталога их нет."""
    return list(row.get("custom_files") or [])


def custom_file_urls(rows: list[dict]) -> set[str]:
    """Адреса файлов своих позиций — то, что освобождается, когда позиция уходит."""
    urls: set[str] = set()
    for row in rows:
        for f in custom_files(row):
            urls.update(u for u in (f.get("url"), f.get("thumbnail_url")) if u)
    return urls


def offer_item(row: dict) -> OfferItemResponse:
    price = row.get("price_kopecks")
    if row.get("product_id") is None:
        files = [OfferItemFile(**f) for f in custom_files(row)]
        cover = next((f for f in files if f.kind == FileKind.IMAGE), None)
        return OfferItemResponse(
            kind=OfferItemKind.CUSTOM,
            product_id=None,

            name=row.get("custom_name") or row["name"],
            description=row.get("custom_description"),
            image_url=(cover.thumbnail_url or cover.url) if cover else None,
            files=files,
            price_kopecks=price,
            price_from=bool(row.get("price_from")),
            discount_kind=row.get("discount_kind"),
            discount_value=row.get("discount_value"),
            final_price_kopecks=final_price(price, row.get("discount_kind"), row.get("discount_value")),
            is_live=True,
        )
    catalog = row.get("catalog_price_kopecks")
    return OfferItemResponse(
        product_id=row["product_id"],

        name=row["name"],
        image_url=row.get("image_url"),
        price_kopecks=price,
        discount_kind=row.get("discount_kind"),
        discount_value=row.get("discount_value"),
        final_price_kopecks=final_price(price, row.get("discount_kind"), row.get("discount_value")),
        is_live=bool(row.get("is_live")),
        catalog_price_kopecks=catalog if catalog is not None and catalog != price else None,
    )
