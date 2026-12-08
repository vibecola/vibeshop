"""Контакты сотрудников компании: список менеджеров, которых можно указать в предложении."""

import re

import asyncpg
from fastapi import HTTPException

from app.models.procurement import CompanyContact, CompanyContactInput
from app.repositories.companies import CompanyRepository
from app.repositories.procurement_contacts import MAX_CONTACTS, ProcurementContactsRepository
from app.services.procurement_shared import resolve_company_id

NOT_FOUND = "Контакт не найден"
_PHONE_NOISE = re.compile(r"[\s\-()]")


def phone_key(phone: str) -> str:
    """Тот же ключ, что считает репозиторий в SQL: без пробелов, дефисов и скобок."""
    return _PHONE_NOISE.sub("", phone)


def _contact(row: dict) -> CompanyContact:
    return CompanyContact(id=row["id"], name=row["name"], phone=row["phone"])


class ProcurementContactsService:
    def __init__(
        self,
        pool: asyncpg.Pool,
        repo: ProcurementContactsRepository | None = None,
        companies: CompanyRepository | None = None,
    ):
        self.repo = repo or ProcurementContactsRepository(pool)
        self.companies = companies or CompanyRepository(pool)

    async def list_contacts(self, user: dict) -> list[CompanyContact]:
        company_id = await resolve_company_id(user, self.companies)
        return [_contact(r) for r in await self.repo.list_contacts(company_id)]

    async def create(self, user: dict, body: CompanyContactInput) -> tuple[CompanyContact, bool]:
        """(контакт, создан ли новый): тот же телефон второй раз возвращает существующий."""
        company_id = await resolve_company_id(user, self.companies)
        key = phone_key(body.phone)
        existing = await self.repo.find_by_phone(company_id, key)
        if existing:
            return _contact(existing), False
        row = await self.repo.insert(company_id, body.name, body.phone)
        if row is None:
            # Либо лимит, либо параллельный запрос только что добавил этот номер.
            existing = await self.repo.find_by_phone(company_id, key)
            if existing:
                return _contact(existing), False
            raise HTTPException(status_code=409, detail=f"Не больше {MAX_CONTACTS} контактов")
        return _contact(row), True

    async def update(self, user: dict, contact_id: int, body: CompanyContactInput) -> CompanyContact:
        company_id = await resolve_company_id(user, self.companies)
        if await self.repo.find_by_phone(company_id, phone_key(body.phone), exclude_id=contact_id):
            raise HTTPException(status_code=409, detail="Такой номер уже есть в контактах")
        row = await self.repo.update(company_id, contact_id, body.name, body.phone)
        if row is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return _contact(row)

    async def delete(self, user: dict, contact_id: int) -> None:
        company_id = await resolve_company_id(user, self.companies)
        if not await self.repo.delete(company_id, contact_id):
            raise HTTPException(status_code=404, detail=NOT_FOUND)
