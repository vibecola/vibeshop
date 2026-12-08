"""Комплектация глазами админа: все проекты и заявки площадки, только чтение.

Админка показывает заявки всех дизайнеров. Предложения в карточке заявки
читаются теми же запросами, что у дизайнера.

Клиента дизайнера (`client_name`, `client_phone`, `client_note`) отсюда не
выбирают вовсе: его не видит ни одна компания, и админке он не нужен.

Удалённые проекты и проекты удалённых аккаунтов в ленту не попадают.
"""

import asyncpg

from app.repositories.procurement import _C_READY, _escape_like

# Проект жив и его дизайнер тоже.
_LIVE_SQL = "pp.deleted_at IS NULL AND sp.deleted_at IS NULL AND su.deleted_at IS NULL"

_PROJECT_FROM_SQL = """
    FROM mydb.procurement_projects pp
    JOIN mydb.specialists sp ON sp.id = pp.specialist_id
    JOIN mydb.users su ON su.id = sp.user_id
    LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
"""

_REQUEST_FROM_SQL = """
    FROM mydb.procurement_requests r
    JOIN mydb.procurement_projects pp ON pp.id = r.project_id
    JOIN mydb.specialists sp ON sp.id = pp.specialist_id
    JOIN mydb.users su ON su.id = sp.user_id
    LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
"""

# Предложения, которые видит дизайнер: компания жива и допущена к разделу. Те же
# условия, что у `list_offers_for_request`, иначе число в строке разошлось бы с карточкой.
_OFFERS_SQL = f"""
    FROM mydb.procurement_offers o
    JOIN mydb.companies c ON c.id = o.company_id
    JOIN mydb.users cu ON cu.id = c.user_id
    WHERE cu.deleted_at IS NULL AND {_C_READY}
"""

_DESIGNER_COLUMNS = """
    sp.id AS specialist_id, sp.full_name AS designer_name,
    sp.phone_number AS designer_phone,
    COALESCE(sp.avatar_thumbnail, sp.avatar) AS designer_avatar_url
"""

_REQUEST_COLUMNS = f"""
    r.id, r.project_id, r.title, r.text,
    COALESCE(r.budget_kopecks, pp.budget_kopecks) AS budget_kopecks,
    COALESCE(r.deadline, pp.deadline) AS deadline,
    r.status, r.category_source, r.created_at, r.updated_at, r.closed_at,
    pp.status AS project_status, ci.name AS city_name,
    mydb.live_category_id(r.category_id) AS live_category_id,
    cat.name AS category_name,
    {_DESIGNER_COLUMNS},
    (SELECT COUNT(*) {_OFFERS_SQL} AND o.request_id = r.id) AS offers_count,
    (SELECT string_agg(c.name, ', ' ORDER BY o.accepted_at) {_OFFERS_SQL}
      AND o.request_id = r.id AND o.status = 'accepted') AS accepted_company_name
"""


def _like(q: str | None) -> str | None:
    q = (q or "").strip()
    return f"%{_escape_like(q)}%" if q else None


def _company_match(request_alias: str, param: str) -> str:
    """Есть предложение компании с таким названием — поиск «на что ответила компания»."""
    return (
        f"EXISTS (SELECT 1 FROM mydb.procurement_offers so JOIN mydb.companies sc ON sc.id = so.company_id"
        f" WHERE so.request_id = {request_alias}.id AND sc.name ILIKE {param})"
    )


class AdminProcurementRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_requests(
        self,
        *,
        q: str | None = None,
        status: str | None = None,
        project_id: int | None = None,
        offset: int = 0,
        limit: int | None = None,
    ) -> tuple[list[dict], int]:
        where = [_LIVE_SQL]
        params: list = []
        if status:
            params.append(status)
            where.append(f"r.status = ${len(params)}")
        if project_id is not None:
            params.append(project_id)
            where.append(f"r.project_id = ${len(params)}")
        pattern = _like(q)
        if pattern:
            params.append(pattern)
            p = f"${len(params)}"
            where.append(
                f"(r.text ILIKE {p} OR sp.full_name ILIKE {p} OR {_company_match('r', p)})"
            )
        where_sql = " AND ".join(f"({w})" for w in where)
        page_sql = ""
        if limit is not None:
            page_sql = f"OFFSET ${len(params) + 1} LIMIT ${len(params) + 2}"
        rows = await self.pool.fetch(
            f"""
            SELECT {_REQUEST_COLUMNS}
            {_REQUEST_FROM_SQL}
            LEFT JOIN mydb.categories cat ON cat.id = mydb.live_category_id(r.category_id)
            WHERE {where_sql}
            ORDER BY r.created_at DESC, r.id DESC
            {page_sql}
            """,
            *params,
            *((offset, limit) if limit is not None else ()),
        )
        total = await self.pool.fetchval(f"SELECT COUNT(*) {_REQUEST_FROM_SQL} WHERE {where_sql}", *params)
        return [dict(r) for r in rows], int(total or 0)

    async def get_request(self, request_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            f"""
            SELECT {_REQUEST_COLUMNS}
            {_REQUEST_FROM_SQL}
            LEFT JOIN mydb.categories cat ON cat.id = mydb.live_category_id(r.category_id)
            WHERE r.id = $1 AND {_LIVE_SQL}
            """,
            request_id,
        )
        return dict(row) if row else None

    async def list_request_recipients(self, request_id: int) -> list[dict]:
        """Воронка заявки по компаниям: кому разослали, что с письмом, открыли ли, ответили ли."""
        rows = await self.pool.fetch(
            """
            WITH ids AS (
                SELECT company_id FROM mydb.procurement_request_notified WHERE request_id = $1
                UNION
                SELECT company_id FROM mydb.procurement_offers WHERE request_id = $1
            )
            SELECT c.id AS company_id, c.name AS company_name,
                   n.notified_at, n.email_status, n.email_error, n.email_at,
                   -- Ответила — значит открыла: строки просмотров пишутся только с миграции 210,
                   -- и без этого компания, ответившая раньше, выглядела бы «не открывшей».
                   (v.company_id IS NOT NULL OR o.company_id IS NOT NULL) AS viewed,
                   v.first_viewed_at, v.first_source,
                   o.status AS offer_status, o.updated_at AS offer_at
            FROM ids
            JOIN mydb.companies c ON c.id = ids.company_id
            LEFT JOIN mydb.procurement_request_notified n ON n.request_id = $1 AND n.company_id = c.id
            LEFT JOIN mydb.procurement_request_views v ON v.request_id = $1 AND v.company_id = c.id
            LEFT JOIN mydb.procurement_offers o ON o.request_id = $1 AND o.company_id = c.id
            ORDER BY n.notified_at NULLS LAST, c.name, c.id
            """,
            request_id,
        )
        return [dict(r) for r in rows]

    async def list_projects(
        self, *, q: str | None, status: str | None, offset: int, limit: int
    ) -> tuple[list[dict], int]:
        where = [_LIVE_SQL]
        params: list = []
        if status:
            params.append(status)
            where.append(f"pp.status = ${len(params)}")
        pattern = _like(q)
        if pattern:
            params.append(pattern)
            p = f"${len(params)}"
            where.append(
                f"(pp.id::text ILIKE {p} OR sp.full_name ILIKE {p} OR EXISTS ("
                f"SELECT 1 FROM mydb.procurement_requests r WHERE r.project_id = pp.id"
                f" AND (r.text ILIKE {p} OR {_company_match('r', p)})))"
            )
        where_sql = " AND ".join(f"({w})" for w in where)
        rows = await self.pool.fetch(
            f"""
            SELECT pp.id, pp.status, pp.created_at, pp.updated_at,
                   ci.name AS city_name, {_DESIGNER_COLUMNS},
                   (SELECT COUNT(*) FROM mydb.procurement_requests r
                     WHERE r.project_id = pp.id AND r.replaced_at IS NULL) AS requests_count,
                   (SELECT COUNT(*) FROM mydb.procurement_requests r
                     WHERE r.project_id = pp.id AND r.status = 'open') AS open_requests_count,
                   (SELECT COUNT(*) {_OFFERS_SQL}
                      AND o.request_id IN (SELECT r.id FROM mydb.procurement_requests r
                                           WHERE r.project_id = pp.id AND r.replaced_at IS NULL)) AS offers_count
            {_PROJECT_FROM_SQL}
            WHERE {where_sql}
            ORDER BY pp.created_at DESC, pp.id DESC
            OFFSET ${len(params) + 1} LIMIT ${len(params) + 2}
            """,
            *params,
            offset,
            limit,
        )
        total = await self.pool.fetchval(f"SELECT COUNT(*) {_PROJECT_FROM_SQL} WHERE {where_sql}", *params)
        return [dict(r) for r in rows], int(total or 0)

    async def get_project(self, project_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            f"""
            SELECT pp.id, pp.status, pp.created_at, pp.updated_at,
                   ci.name AS city_name, {_DESIGNER_COLUMNS}
            {_PROJECT_FROM_SQL}
            WHERE pp.id = $1 AND {_LIVE_SQL}
            """,
            project_id,
        )
        return dict(row) if row else None

    async def get_offer(self, offer_id: int) -> dict | None:
        """Предложение по id — для истории правок; заявка должна быть в ленте."""
        row = await self.pool.fetchrow(
            f"""
            SELECT o.id, o.request_id, o.company_id
            FROM mydb.procurement_offers o
            JOIN mydb.procurement_requests r ON r.id = o.request_id
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            JOIN mydb.specialists sp ON sp.id = pp.specialist_id
            JOIN mydb.users su ON su.id = sp.user_id
            WHERE o.id = $1 AND {_LIVE_SQL}
            """,
            offer_id,
        )
        return dict(row) if row else None
