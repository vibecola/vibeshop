"""Контакты сотрудников компании для предложений комплектации (mydb.procurement_company_contacts)."""

import asyncpg

MAX_CONTACTS = 50

# Один и тот же номер, записанный по-разному, считается одним: пробелы, дефисы и скобки не различают.
_PHONE_KEY = r"regexp_replace(phone, '[\s\-()]', '', 'g')"
_COLS = "id, name, phone"


class ProcurementContactsRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_contacts(self, company_id: int) -> list[dict]:
        rows = await self.pool.fetch(
            f"SELECT {_COLS} FROM mydb.procurement_company_contacts WHERE company_id = $1 "
            "ORDER BY lower(name), id",
            company_id,
        )
        return [dict(r) for r in rows]

    async def find_by_phone(self, company_id: int, phone_key: str, exclude_id: int | None = None) -> dict | None:
        row = await self.pool.fetchrow(
            f"SELECT {_COLS} FROM mydb.procurement_company_contacts "
            f"WHERE company_id = $1 AND {_PHONE_KEY} = $2 AND ($3::bigint IS NULL OR id <> $3) "
            "ORDER BY id LIMIT 1",
            company_id,
            phone_key,
            exclude_id,
        )
        return dict(row) if row else None

    async def insert(self, company_id: int, name: str, phone: str) -> dict | None:
        """None, если у компании уже MAX_CONTACTS: лимит проверяется в самом INSERT."""
        row = await self.pool.fetchrow(
            "INSERT INTO mydb.procurement_company_contacts (company_id, name, phone) "
            "SELECT $1, $2, $3 "
            "WHERE (SELECT count(*) FROM mydb.procurement_company_contacts WHERE company_id = $1) < $4 "
            f"RETURNING {_COLS}",
            company_id,
            name,
            phone,
            MAX_CONTACTS,
        )
        return dict(row) if row else None

    async def update(self, company_id: int, contact_id: int, name: str, phone: str) -> dict | None:
        row = await self.pool.fetchrow(
            "UPDATE mydb.procurement_company_contacts SET name = $3, phone = $4 "
            f"WHERE id = $2 AND company_id = $1 RETURNING {_COLS}",
            company_id,
            contact_id,
            name,
            phone,
        )
        return dict(row) if row else None

    async def delete(self, company_id: int, contact_id: int) -> bool:
        deleted = await self.pool.fetchval(
            "DELETE FROM mydb.procurement_company_contacts WHERE id = $2 AND company_id = $1 RETURNING id",
            company_id,
            contact_id,
        )
        return deleted is not None
