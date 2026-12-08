"""Скидка компании на свой каталог — промокод «БЛАГО» (NEC-612).

Одна действующая скидка: процент, охват и, если компания его назвала, день
окончания. Без дня скидка бессрочная и кончается только снятием. Охват — весь
каталог или выбранные категории (с подкатегориями) и отдельные товары, плюс
флажок «без акционных», который явно выбранный товар перебивает. Цена в товарах
не меняется — её считает база в корзине и при оформлении
(mydb.product_blago_promo), поэтому всё, что здесь происходит после записи, —
строка в журнале. Витрина и поиск скидку не показывают.

Компания ставит скидку себе (`get_current/set/cancel/history`), админ — любой
компании (`*_for`); правила одни.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import asyncpg
from fastapi import HTTPException

from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity, ActivitySource
from app.models.company_discounts import (
    AdminDiscountRow,
    AdminDiscountsResponse,
    CompanyDiscountHistoryResponse,
    CompanyDiscountResponse,
    CompanyDiscountSet,
    CurrentCompanyDiscountResponse,
    DiscountCategoryOption,
    DiscountCategoryRef,
    DiscountProductRef,
)
from app.models.users import UserType
from app.repositories.companies import CompanyRepository
from app.repositories.company_discounts import CompanyDiscountRepository
from app.services.activity import record_user_activity
from app.utils.activity_diff import build_changes
from app.utils.logging import get_logger

logger = get_logger("services.company_discounts")

# Та же зона, в которой режут сутки заказы и аналитика.
MSK = ZoneInfo("Europe/Moscow")
SCOPES = ("all", "selected")
MAX_DAYS_AHEAD = 365
MAX_CATEGORIES = 100
MAX_PRODUCTS = 1000
_LOGGED_FIELDS = ("percent", "scope", "exclude_on_sale", "ends_at", "categories_count", "products_count")


def ends_at_for(ends_on: date) -> datetime:
    """Скидка действует по выбранный день включительно — до полуночи по Москве."""
    return datetime.combine(ends_on + timedelta(days=1), time.min, MSK)


def _response(row, selection: tuple[list, list] | None = None) -> CompanyDiscountResponse:
    ends_at = row["ends_at"]
    ends_on = None if ends_at is None else (ends_at.astimezone(MSK) - timedelta(seconds=1)).date()
    categories, products = selection or ([], [])
    return CompanyDiscountResponse(
        id=row["id"],
        percent=row["percent"],
        scope=row["scope"],
        exclude_on_sale=row.get("exclude_on_sale") or False,
        ends_at=row["ends_at"],
        ends_on=ends_on,
        created_at=row["created_at"],
        ended_at=row["ended_at"],
        end_reason=row["end_reason"],
        categories=[DiscountCategoryRef(id=c["id"], name=c["name"]) for c in categories],
        products=[
            DiscountProductRef(id=p["id"], name=p["name"], sku=p["sku"], on_sale=bool(p["on_sale"]))
            for p in products
        ],
    )


def _logged(row, categories_count: int | None = None, products_count: int | None = None) -> dict:
    data = dict(row)
    if categories_count is not None:
        data["categories_count"] = categories_count
        data["products_count"] = products_count
    return {field: data.get(field) for field in _LOGGED_FIELDS}


def _unique(ids: list[int]) -> list[int]:
    return list(dict.fromkeys(ids))


def _ids_text(ids: list[int]) -> str:
    return ", ".join(str(i) for i in ids)


class CompanyDiscountService:
    def __init__(
        self,
        pool: asyncpg.Pool,
        repo: CompanyDiscountRepository,
        company_repo: CompanyRepository,
    ):
        self.pool = pool
        self.repo = repo
        self.company_repo = company_repo

    async def _company_id(self, user: dict) -> int:
        if user.get("user_type") != UserType.COMPANY:
            raise HTTPException(status_code=403, detail="Скидки доступны только компаниям")
        return await self.company_repo.get_id_by_user_id(user["id"])

    async def require_company(self, company_id: int) -> None:
        """Админский путь: компания из адреса должна существовать."""
        if not await self.repo.company_exists(company_id):
            raise HTTPException(status_code=404, detail="Компания не найдена")

    @staticmethod
    def _validate(body: CompanyDiscountSet) -> tuple[list[int], list[int]]:
        """Проверить тело и вернуть набор к записи (без повторов; при 'all' — пустой)."""
        if not 1 <= body.percent <= 99:
            raise HTTPException(status_code=400, detail="Скидка должна быть от 1 до 99 процентов")
        if body.scope not in SCOPES:
            raise HTTPException(
                status_code=400, detail="Охват скидки: все товары или выбранные категории и товары"
            )
        if body.ends_on is not None:
            today = datetime.now(MSK).date()
            if body.ends_on < today:
                raise HTTPException(status_code=400, detail="Дата окончания скидки уже прошла")
            if body.ends_on > today + timedelta(days=MAX_DAYS_AHEAD):
                raise HTTPException(status_code=400, detail="Скидку можно поставить не дольше чем на год")
        if body.scope == "all":
            # Набор при «всех товарах» ничего не значит; сохранённый, он бы
            # молча включил явный выбор поверх флажка «без акционных».
            return [], []
        category_ids, product_ids = _unique(body.category_ids), _unique(body.product_ids)
        if not category_ids and not product_ids:
            raise HTTPException(status_code=422, detail="Выберите категории или товары")
        if len(category_ids) > MAX_CATEGORIES:
            raise HTTPException(status_code=422, detail="Слишком много категорий")
        if len(product_ids) > MAX_PRODUCTS:
            raise HTTPException(status_code=422, detail="Слишком много товаров — выберите категорию")
        return category_ids, product_ids

    async def _check_selection(self, company_id: int, category_ids: list[int], product_ids: list[int]) -> None:
        if product_ids:
            foreign = await self.repo.foreign_product_ids(company_id, product_ids)
            if foreign:
                raise HTTPException(status_code=422, detail=f"Товары не найдены: {_ids_text(foreign)}")
            uncategorized = await self.repo.uncategorized_product_ids(company_id, product_ids)
            if uncategorized:
                raise HTTPException(
                    status_code=422,
                    detail=f"Товары без раздела нельзя выбрать: {_ids_text(uncategorized)}",
                )
        if category_ids:
            missing = await self.repo.missing_category_ids(category_ids)
            if missing:
                raise HTTPException(status_code=422, detail=f"Категории не найдены: {_ids_text(missing)}")

    async def _current(self, company_id: int, row) -> CurrentCompanyDiscountResponse:
        options = [DiscountCategoryOption(**dict(o)) for o in await self.repo.list_category_options(company_id)]
        if row is None:
            return CurrentCompanyDiscountResponse(category_options=options)
        return CurrentCompanyDiscountResponse(
            discount=_response(row, await self.repo.get_selection(row["id"])),
            products_affected=await self.repo.count_affected(company_id),
            category_options=options,
        )

    # --- Компания: себе ---

    async def get_current(self, user: dict) -> CurrentCompanyDiscountResponse:
        return await self.get_current_for(await self._company_id(user))

    async def set(self, user: dict, body: CompanyDiscountSet) -> CurrentCompanyDiscountResponse:
        return await self.set_for(await self._company_id(user), body, actor_user_id=user["id"])

    async def cancel(self, user: dict) -> None:
        await self.cancel_for(await self._company_id(user))

    async def history(self, user: dict, limit: int, offset: int) -> CompanyDiscountHistoryResponse:
        return await self.history_for(await self._company_id(user), limit, offset)

    # --- По id компании: и кабинет, и админ ---

    async def get_current_for(self, company_id: int) -> CurrentCompanyDiscountResponse:
        return await self._current(company_id, await self.repo.get_active(company_id))

    async def set_for(
        self, company_id: int, body: CompanyDiscountSet, actor_user_id: int | None
    ) -> CurrentCompanyDiscountResponse:
        """Поставить скидку или заменить действующую.

        `actor_user_id` пишется в строку как автор; в журнале актор берётся из
        сессии запроса, а владелец события — эта компания, кто бы ни правил.
        """
        category_ids, product_ids = self._validate(body)
        await self._check_selection(company_id, category_ids, product_ids)
        try:
            previous, created = await self.repo.replace(
                company_id,
                body.percent,
                body.scope,
                None if body.ends_on is None else ends_at_for(body.ends_on),
                actor_user_id,
                exclude_on_sale=body.exclude_on_sale,
                category_ids=category_ids,
                product_ids=product_ids,
            )
        except asyncpg.UniqueViolationError:
            # Второй из двух одновременных запросов: первый уже поставил скидку.
            raise HTTPException(
                status_code=409, detail="Скидка только что изменена. Обновите страницу"
            ) from None
        except asyncpg.ForeignKeyViolationError:
            # Товар удалили физически между проверкой и записью.
            raise HTTPException(status_code=422, detail="Товары не найдены. Обновите страницу") from None
        # Прежняя строка могла быть просрочена, но ещё не закрыта проходом. Для
        # человека её уже не было: это новая скидка, а истечение пишется
        # отдельно, как записал бы его проход.
        replaced = previous if previous is not None and previous["end_reason"] != "expired" else None
        if previous is not None and replaced is None:
            await _record_expiry(self.pool, previous)
        await record_user_activity(
            self.pool,
            action=ActivityAction.UPDATED if replaced is not None else ActivityAction.CREATED,
            entity_type=ActivityEntity.COMPANY_DISCOUNT,
            entity_id=created["id"],
            company_id=company_id,
            metadata=build_changes(
                _logged(created, len(category_ids), len(product_ids)),
                entity=ActivityEntity.COMPANY_DISCOUNT,
                before=_logged(replaced) if replaced is not None else {},
            ),
        )
        return await self._current(company_id, created)

    async def cancel_for(self, company_id: int) -> None:
        closed = await self.repo.cancel(company_id)
        if closed is None:
            raise HTTPException(status_code=404, detail="Действующей скидки нет")
        await record_user_activity(
            self.pool,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.COMPANY_DISCOUNT,
            entity_id=closed["id"],
            company_id=company_id,
            metadata=build_changes(
                dict.fromkeys(_LOGGED_FIELDS),
                entity=ActivityEntity.COMPANY_DISCOUNT,
                before=_logged(closed),
            ),
        )

    async def summary(self, status: str, query: str | None, limit: int, offset: int) -> AdminDiscountsResponse:
        rows = await self.repo.summary(status, query, limit, offset)
        return AdminDiscountsResponse(
            items=[
                AdminDiscountRow(
                    company_id=row["company_id"],
                    company_name=row["company_name"],
                    discount=_response(row),
                    categories_count=row["categories_count"],
                    products_count=row["products_count"],
                    created_by_kind="admin" if row["created_by_is_admin"] else "company",
                    created_by_user_id=row["created_by_user_id"],
                    orders_30d=row["orders_30d"],
                    promo_discount_30d=row["promo_discount_30d"],
                )
                for row in rows
            ],
            total=int(rows[0]["total_count"]) if rows else 0,
        )

    async def history_for(self, company_id: int, limit: int, offset: int) -> CompanyDiscountHistoryResponse:
        rows, total = await self.repo.list_history(company_id, limit, offset)
        return CompanyDiscountHistoryResponse(items=[_response(row) for row in rows], total=total)


async def _record_expiry(pool: asyncpg.Pool, row) -> None:
    await record_user_activity(
        pool,
        action=ActivityAction.STATUS_CHANGED,
        entity_type=ActivityEntity.COMPANY_DISCOUNT,
        entity_id=row["id"],
        company_id=row["company_id"],
        actor_kind=ActivityActorKind.SYSTEM,
        actor_label="discount-expiry",
        source=ActivitySource.SYSTEM,
        metadata={"fields": ["end_reason"], "changes": {"end_reason": [None, "expired"]}},
    )


async def expire_due_discounts(pool: asyncpg.Pool) -> int:
    """Закрыть просроченные скидки и записать истечение в журнал.

    Промокод перестаёт срабатывать сам — функция смотрит на ends_at.
    Поиск скидку не отражает, переиндексировать нечего.
    """
    repo = CompanyDiscountRepository(pool)
    closed = await repo.expire_due()
    for row in closed:
        await _record_expiry(pool, row)

    if closed:
        logger.info("Company discounts expired | count=%d", len(closed))
    return len(closed)
