"""Услуги компании: чтение, создание, сохранение и удаление по одной."""

import asyncpg

from app.repositories.companies import CompanyRepository

# Класс advisory-лока на компанию: лимит числа услуг и уникальность названия
# проверяются чтением, и без лока две вкладки прошли бы проверку обе.
_SERVICES_LOCK_CLASS = 184

_COLUMNS = """
    id, company_id, kind, name, description, price_type, price_rub, unit,
    price_note, images, duration, lead_time, area, warranty_months, included, steps,
    is_published, city_ids, is_online, position, created_at, updated_at
"""

_SELECT_ALL = f"""
    SELECT {_COLUMNS}
    FROM mydb.company_services
    WHERE company_id = $1 AND ($2 OR is_published)
    ORDER BY position, id
"""

_SELECT_ONE = f"""
    SELECT {_COLUMNS}
    FROM mydb.company_services
    WHERE company_id = $1 AND id = $2
"""

# Одна услуга по id для публичной ручки — с шапкой компании: по ссылке экран
# открывается без её карточки. Видимость повторяет карточку компании
# (CompanyRepository._PUBLIC_SQL): услуга публична, только когда публична её
# компания, иначе ссылка на услугу открывала бы скрытую компанию в обход неё.
# Владелец ($2) и админ ($3) видят и черновики.
_S_COLUMNS = ", ".join(f"s.{c.strip()}" for c in _COLUMNS.split(","))

_SELECT_VISIBLE = f"""
    SELECT {_S_COLUMNS},
           c.name AS company_name, c.logo_thumbnail AS company_logo_thumbnail
    FROM mydb.company_services s
    JOIN mydb.companies c ON c.id = s.company_id
    WHERE s.id = $1
      AND (
          $3::boolean
          OR ($2::int IS NOT NULL AND c.user_id = $2)
          OR (s.is_published AND {CompanyRepository._PUBLIC_SQL})
      )
"""


class ServiceLimitReached(Exception):
    """У компании уже максимум услуг."""


class ServiceNameTaken(Exception):
    """У компании уже есть услуга с таким названием (без учёта регистра)."""


def _values(data: dict) -> list:
    return [
        data["kind"], data["name"], data.get("description"), data["price_type"],
        data.get("price_rub"), data.get("unit"), data.get("price_note"),
        data.get("images") or [], data.get("duration"), data.get("lead_time"),
        data.get("area"), data.get("warranty_months"),
        data.get("included") or [], data.get("steps") or [],
        bool(data.get("is_published")),
        data.get("city_ids"), bool(data.get("is_online")),
    ]


class CompanyServicesRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def get_for_company(self, company_id: int, *, include_drafts: bool = True) -> list[dict]:
        """Услуги компании в порядке показа. Карточке компании — только
        опубликованные (`include_drafts=False`), кабинету и админке — все."""
        rows = await self.pool.fetch(_SELECT_ALL, company_id, include_drafts)
        return [dict(r) for r in rows]

    async def get_one(self, company_id: int, service_id: int) -> dict | None:
        row = await self.pool.fetchrow(_SELECT_ONE, company_id, service_id)
        return dict(row) if row else None

    async def get_visible(
        self, service_id: int, user_id: int | None, is_admin: bool
    ) -> dict | None:
        """Услуга, которую этот зритель вправе видеть, или None — без различия
        «нет такой» и «не ваша»."""
        row = await self.pool.fetchrow(_SELECT_VISIBLE, service_id, user_id, is_admin)
        return dict(row) if row else None

    @staticmethod
    async def _lock_and_check(
        conn, company_id: int, name: str, exclude_id: int | None, limit: int | None
    ) -> None:
        await conn.execute("SELECT pg_advisory_xact_lock($1, $2)", _SERVICES_LOCK_CLASS, company_id)
        if limit is not None:
            count = await conn.fetchval(
                "SELECT count(*) FROM mydb.company_services WHERE company_id = $1", company_id
            )
            if count >= limit:
                raise ServiceLimitReached
        taken = await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM mydb.company_services
                WHERE company_id = $1 AND lower(name) = lower($2)
                  AND ($3::int IS NULL OR id <> $3)
            )
            """,
            company_id, name, exclude_id,
        )
        if taken:
            raise ServiceNameTaken

    async def create(self, company_id: int, data: dict, limit: int) -> dict:
        """Новая услуга встаёт в конец списка."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await self._lock_and_check(conn, company_id, data["name"], None, limit)
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO mydb.company_services
                        (company_id, kind, name, description, price_type, price_rub, unit,
                         price_note, images, duration, lead_time, area, warranty_months,
                         included, steps, is_published, city_ids, is_online, position)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16,
                            $17, $18,
                            (SELECT COALESCE(max(position) + 1, 0)
                               FROM mydb.company_services WHERE company_id = $1))
                    RETURNING {_COLUMNS}
                    """,
                    company_id, *_values(data),
                )
        return dict(row)

    async def update(self, company_id: int, service_id: int, data: dict) -> dict | None:
        """Сохранить услугу целиком. None — такой услуги у компании нет."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await self._lock_and_check(conn, company_id, data["name"], service_id, None)
                row = await conn.fetchrow(
                    f"""
                    UPDATE mydb.company_services SET
                        kind = $3, name = $4, description = $5, price_type = $6,
                        price_rub = $7, unit = $8, price_note = $9, images = $10,
                        duration = $11, lead_time = $12, area = $13, warranty_months = $14,
                        included = $15, steps = $16, is_published = $17,
                        city_ids = $18, is_online = $19, updated_at = now()
                    WHERE company_id = $1 AND id = $2
                    RETURNING {_COLUMNS}
                    """,
                    company_id, service_id, *_values(data),
                )
        return dict(row) if row else None

    async def existing_city_ids(self, city_ids: list[int]) -> set[int]:
        """Какие из городов есть в справочнике — FK на элементы массива нет."""
        rows = await self.pool.fetch(
            "SELECT id FROM mydb.cities WHERE id = ANY($1::int[])", city_ids
        )
        return {r["id"] for r in rows}

    async def delete(self, company_id: int, service_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            f"""
            DELETE FROM mydb.company_services
            WHERE company_id = $1 AND id = $2
            RETURNING {_COLUMNS}
            """,
            company_id, service_id,
        )
        return dict(row) if row else None
