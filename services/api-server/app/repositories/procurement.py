"""Проекты комплектации, заявки и предложения поставщиков."""

import json
from datetime import datetime
from uuid import UUID

import asyncpg

from app.models.procurement import MAX_CATEGORY_ATTEMPTS, THREAD_PAGE_DEFAULT
from app.utils.procurement_pilot import company_ready_sql, company_sql_filter, specialist_sql_filter
from app.utils.procurement_revisions import build_snapshot, item_key, rejected_snapshot, revision_kind, same_offer


class RequestClosed(Exception):
    """Заявка уже не принимает предложений (закрыта, отменена или её нет)."""


class OfferAccepted(Exception):
    """Дизайнер уже выбрал это предложение: снять его нельзя."""


# Компания допущена к разделу; участник пилота допущен и без модерации.
_C_READY = company_ready_sql("c")

# Категории, в которых продают для заявки r: её категория с поддеревом и услуги изготовления
# на заказ, связанные с ней, её предками или потомками. Общая часть двух форм ниже.
_SELLER_CATEGORY_CTE = """
        WITH RECURSIVE tree(id, depth) AS (
            SELECT mydb.live_category_id(r.category_id), 0
            UNION
            SELECT c.id, tree.depth + 1
            FROM tree JOIN mydb.categories c ON c.parent_id = tree.id
            WHERE tree.depth < 20),
        up(id, depth) AS (
            SELECT mydb.live_category_id(r.category_id), 0
            UNION
            SELECT c.parent_id, up.depth + 1
            FROM up JOIN mydb.categories c ON c.id = up.id
            WHERE c.parent_id IS NOT NULL AND up.depth < 20),
        seller_category(id) AS (
            SELECT id FROM tree
            UNION
            SELECT mydb.live_category_id(l.source_category_id)
            FROM mydb.procurement_category_links l
            WHERE mydb.live_category_id(l.target_category_id) IN (SELECT id FROM tree UNION SELECT id FROM up))
"""

_SELLER_PRODUCTS_SQL = """
        FROM mydb.products vp
        JOIN mydb.productgroup vpg ON vpg.id = vp.group_id
        JOIN seller_category sc ON sc.id = vpg.category_id
        WHERE vp.is_published AND vp.deleted_at IS NULL AND vpg.deleted_at IS NULL
"""

# Направления компании (миграция 236), подходящие заявке r: категория тега направления лежит
# в поддереве категории заявки или среди её предков. Направление «Освещение» видит заявку
# на бра, а «Бра» — заявку на освещение вообще, так же как товар в подкатегории.
# Нужны `tree` и `up` из _SELLER_CATEGORY_CTE.
_DIRECTION_MATCH_SQL = """
        FROM mydb.company_directions d
        JOIN mydb.company_direction_tags dc ON dc.direction_id = d.id
        WHERE mydb.live_category_id(dc.category_id) IN (SELECT id FROM tree UNION SELECT id FROM up)
"""

# Продаёт ли компания {company} для заявки r: проверка одной пары «заявка × компания».
# Продаёт — это товар в каталоге или направление из описания компании.
REQUEST_SELLER_SQL = f"""
    (mydb.live_category_id(r.category_id) IS NOT NULL
    AND EXISTS (
        {_SELLER_CATEGORY_CTE}
        SELECT 1
        {_SELLER_PRODUCTS_SQL}
          AND vpg.company_id = {{company}}
        UNION ALL
        SELECT 1
        {_DIRECTION_MATCH_SQL}
          AND d.company_id = {{company}}))
"""

# Все компании, которые продают для заявки r, одним набором. Дерево категорий обходится
# один раз на заявку, а не на каждую пару «заявка × компания»: через REQUEST_SELLER_SQL
# по всем компаниям счётчик «увидят N компаний» на проекте из восьми заявок шёл секундами.
_REQUEST_SELLERS_LATERAL_SQL = f"""
    CROSS JOIN LATERAL (
        {_SELLER_CATEGORY_CTE}
        SELECT DISTINCT vpg.company_id
        FROM seller_category sc
        JOIN mydb.productgroup vpg ON vpg.category_id = sc.id
        WHERE vpg.deleted_at IS NULL
          AND mydb.live_category_id(r.category_id) IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM mydb.products vp
              WHERE vp.group_id = vpg.id AND vp.is_published AND vp.deleted_at IS NULL)
        UNION
        SELECT d.company_id
        {_DIRECTION_MATCH_SQL}
          AND mydb.live_category_id(r.category_id) IS NOT NULL
    ) seller
"""

# Почему заявка r у компании {company}: сколько её товаров подходит заявке и первое
# подходящее направление. Каталог главнее: «у вас 5 трековых систем» убедительнее слов.
_MATCH_REASON_LATERAL_SQL = f"""
    LEFT JOIN LATERAL (
        {_SELLER_CATEGORY_CTE}
        SELECT
            (SELECT COUNT(*)::int
             {_SELLER_PRODUCTS_SQL}
               AND vpg.company_id = {{company}}) AS catalog_products,
            (SELECT d.title
             {_DIRECTION_MATCH_SQL}
               AND d.company_id = {{company}}
             ORDER BY d.sort_order, d.id LIMIT 1) AS direction_title
    ) why ON true
"""

# Закрытая заявка остаётся в истории ответившей компании, пока её каталог подходит.
# Название проекта и соседние заявки не участвуют в фильтрации.
_VISIBLE_TEMPLATE = (
    """
    r.replaced_at IS NULL
    AND (r.status = 'open' OR EXISTS (
        SELECT 1 FROM mydb.procurement_offers vo
        WHERE vo.request_id = r.id AND vo.company_id = {company}))
    AND _SELLER_
    AND EXISTS (
        SELECT 1 FROM mydb.companies vc JOIN mydb.users vcu ON vcu.id = vc.user_id
        WHERE vc.id = {company} AND _VC_READY_ AND vcu.deleted_at IS NULL
          AND _PILOT_
          AND (pp.city_id IS NULL OR vc.is_nationwide OR EXISTS (
              SELECT 1 FROM mydb.city_company vcc
              WHERE vcc.company_id = vc.id AND vcc.city_id = pp.city_id)))
    AND pp.deleted_at IS NULL
    AND sp.is_verified AND sp.deleted_at IS NULL AND su.deleted_at IS NULL
    AND _PILOT_DESIGNER_
""".replace("_PILOT_DESIGNER_", specialist_sql_filter("su.username"))
    .replace("_PILOT_", company_sql_filter("vc.id"))
    .replace("_VC_READY_", company_ready_sql("vc"))
)
VISIBLE_TO_COMPANY_SQL = _VISIBLE_TEMPLATE.replace("_SELLER_", REQUEST_SELLER_SQL)

REQUEST_FROM_SQL = """
    FROM mydb.procurement_requests r
    JOIN mydb.procurement_projects pp ON pp.id = r.project_id
    JOIN mydb.specialists sp ON sp.id = pp.specialist_id
    JOIN mydb.users su ON su.id = sp.user_id
"""

# Заявка × компании, которым она видна: адресаты рассылки и счётчик «увидят N компаний».
# Та же формула, что VISIBLE_TO_COMPANY_SQL, только условие «продаёт» стоит соединением
# с набором продавцов заявки, а не проверкой каждой компании каталога.
_VISIBLE_COMPANIES_SQL = f"""
    {REQUEST_FROM_SQL}
    {_REQUEST_SELLERS_LATERAL_SQL}
    JOIN mydb.companies c ON c.id = seller.company_id
    JOIN mydb.users cu ON cu.id = c.user_id
    WHERE {_C_READY}
      AND ({_VISIBLE_TEMPLATE.replace("_SELLER_", "TRUE").format(company="c.id")})
"""

# Подпись сообщения обсуждения в сводке веток: у фото без подписи текст пуст.
_MESSAGE_PREVIEW_SQL = (
    "COALESCE(NULLIF(m.text, ''), CASE WHEN m.files->0->>'kind' = 'image' THEN 'Фото' ELSE 'Файл' END)"
)
# Поля вложения, которые хранятся в сообщении: те же, что у своей позиции предложения.
_MESSAGE_FILE_KEYS = ("url", "thumbnail_url", "kind", "original_name", "size_bytes")

# Новые предложения в открытых заявках: счётчик проекта и общий счётчик в меню дизайнера.
_NEW_OFFERS_SQL = f"""
    FROM mydb.procurement_offers o
    JOIN mydb.procurement_requests r ON r.id = o.request_id
    JOIN mydb.companies c ON c.id = o.company_id
    JOIN mydb.users cu ON cu.id = c.user_id
    WHERE r.status = 'open' AND o.status = 'sent'
      AND cu.deleted_at IS NULL AND {_C_READY}
      AND o.updated_at > COALESCE(r.viewed_at, '-infinity'::timestamptz)
"""

# Предложения одной заявки r так, как их видит дизайнер: живые компании, отклонённые не в счёт.
# Те же условия, что у счётчиков проекта в `list_projects`, — иначе строка заявки и итог разойдутся.
_REQUEST_OFFER_STATS_SQL = f"""
    SELECT count(*) FILTER (WHERE o.status <> 'rejected') AS offers_count,
           bool_or(o.status = 'accepted') IS TRUE AS selected
    FROM mydb.procurement_offers o
    JOIN mydb.companies c ON c.id = o.company_id
    JOIN mydb.users cu ON cu.id = c.user_id
    WHERE o.request_id = r.id AND cu.deleted_at IS NULL AND {_C_READY}
"""

_PROJECT_FIELDS = (
    "title",
    "client_note",
    "city_id",
    "contact_mode",
    "client_name",
    "client_phone",
    "designer_phone",
    "budget_kopecks",
    "deadline",
)
_REQUEST_CONTENT_FIELDS = ("text", "category_id", "category_source", "category_attempts")
_REQUEST_FIELDS = (*_REQUEST_CONTENT_FIELDS, "title", "budget_kopecks", "deadline")

_SORTS = {
    "new": "r.created_at DESC, r.id DESC",
    "deadline": "deadline ASC NULLS LAST, r.created_at DESC, r.id DESC",
    "budget": "budget_kopecks DESC NULLS LAST, r.created_at DESC, r.id DESC",
}

# Вкладки заявок компании $1.
_TAB_CONDITIONS = {
    "new": (
        "r.status = 'open' AND NOT EXISTS ("
        "SELECT 1 FROM mydb.procurement_offers mo WHERE mo.request_id = r.id AND mo.company_id = $1)"
    ),
    "mine": (
        "r.status = 'open' AND EXISTS ("
        "SELECT 1 FROM mydb.procurement_offers mo "
        "WHERE mo.request_id = r.id AND mo.company_id = $1 AND mo.status <> 'accepted')"
    ),
    "won": (
        "r.status = 'open' AND EXISTS (SELECT 1 FROM mydb.procurement_offers mo "
        "WHERE mo.request_id = r.id AND mo.company_id = $1 AND mo.status = 'accepted')"
    ),
    "closed": (
        "r.status IN ('closed', 'cancelled') AND EXISTS ("
        "SELECT 1 FROM mydb.procurement_offers mo WHERE mo.request_id = r.id AND mo.company_id = $1)"
    ),
}


_UNREAD_FOR_COMPANY_SQL = """
    (r.status = 'open' AND NOT EXISTS (
        SELECT 1 FROM mydb.procurement_request_views v
        WHERE v.request_id = r.id AND v.company_id = $1
        AND v.viewed_at >= COALESCE(r.content_updated_at, r.created_at)))
"""
# Непрочитанные компанией $1 сообщения дизайнера в заявке r.
_COMPANY_UNREAD_MESSAGES_SQL = """
    (SELECT COUNT(*) FROM mydb.procurement_request_messages um
     WHERE um.request_id = r.id AND um.company_id = $1
       AND um.sender_role = 'designer' AND um.read_at IS NULL)
"""
_CHANGED_SINCE_OFFER_SQL = """
    (o.id IS NOT NULL AND r.status = 'open' AND r.content_updated_at > o.updated_at)
"""


def _company_list_where(company_id: int, tab: str, q: str | None, category_id: int | None = None) -> tuple[str, list]:
    """Условия списка заявок компании: видимость, вкладка, поиск. Общие для списка и счётчиков по категориям."""
    if tab not in _TAB_CONDITIONS:
        raise ValueError(f"Неизвестная вкладка: {tab}")
    where = [VISIBLE_TO_COMPANY_SQL.format(company="$1"), _TAB_CONDITIONS[tab]]
    params: list = [company_id]
    if q:
        params.append(f"%{_escape_like(q.strip())}%")
        where.append(f"(r.text ILIKE ${len(params)} OR sp.full_name ILIKE ${len(params)} OR EXISTS (SELECT 1 FROM mydb.categories sc WHERE sc.id = mydb.live_category_id(r.category_id) AND sc.name ILIKE ${len(params)}))")
    if category_id is not None:
        params.append(category_id)
        where.append(f"mydb.live_category_id(r.category_id) = ${len(params)}")
    return " AND ".join(f"({w})" for w in where), params


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row(row) -> dict | None:
    return dict(row) if row is not None else None


def _count(tag: str) -> int:
    """'UPDATE 3' -> 3."""
    try:
        return int(tag.rsplit(" ", 1)[-1])
    except (ValueError, AttributeError):
        return 0


def _dynamic_set(fields: dict, allowed: tuple[str, ...], first_param: int) -> tuple[str, list]:
    """SET из белого списка колонок; чужие ключи отбрасываются, в SQL не попадают."""
    clauses: list[str] = []
    values: list = []
    for name in allowed:
        if name in fields:
            values.append(fields[name])
            clauses.append(f"{name} = ${first_param + len(values) - 1}")
    return ", ".join(clauses), values


class ProcurementRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ------------------------------------------------------------------
    # Проекты
    # ------------------------------------------------------------------
    async def create_project(
        self, specialist_id: int, data: dict, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        row = await (conn or self.pool).fetchrow(
            """
            INSERT INTO mydb.procurement_projects
                (specialist_id, title, client_note, city_id, contact_mode, client_name, client_phone,
                 idempotency_key, budget_kopecks, deadline, source_text, initial_requests, designer_phone)
            VALUES ($1, $2, $3, $4, COALESCE($5, 'designer'), $6, $7, $8, $9, $10, $11, $12, $13)
            ON CONFLICT (specialist_id, idempotency_key) DO NOTHING
            RETURNING *
            """,
            specialist_id,
            data["title"],
            data.get("client_note"),
            data.get("city_id"),
            data.get("contact_mode"),
            data.get("client_name"),
            data.get("client_phone"),
            data.get("idempotency_key"),
            data.get("budget_kopecks"),
            data.get("deadline"),
            data.get("source_text"),
            data.get("initial_requests"),
            data.get("designer_phone"),
        )
        return _row(row)

    async def get_project_id_by_key(self, specialist_id: int, key: UUID) -> int | None:
        return await self.pool.fetchval(
            """
            SELECT id FROM mydb.procurement_projects
            WHERE specialist_id = $1 AND idempotency_key = $2
            """,
            specialist_id,
            key,
        )

    async def get_project(
        self, project_id: int, specialist_id: int, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        row = await (conn or self.pool).fetchrow(
            """
            SELECT pp.*, ci.name AS city_name
            FROM mydb.procurement_projects pp
            LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
            WHERE pp.id = $1 AND pp.specialist_id = $2 AND pp.deleted_at IS NULL
            """,
            project_id,
            specialist_id,
        )
        return _row(row)

    async def list_projects(
        self,
        specialist_id: int,
        status: str,
        offset: int,
        limit: int,
        q: str | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> tuple[list[dict], int]:
        ex = conn or self.pool
        where = "pp.specialist_id = $1 AND pp.status = $2 AND pp.deleted_at IS NULL"
        params: list = [specialist_id, status]
        if q and q.strip():
            params.append(f"%{_escape_like(q.strip())}%")
            where += (
                f" AND (pp.title ILIKE ${len(params)} OR pp.client_name ILIKE ${len(params)}"
                " OR EXISTS (SELECT 1 FROM mydb.procurement_requests qr"
                f" WHERE qr.project_id = pp.id AND qr.text ILIKE ${len(params)}))"
            )
        rows = await ex.fetch(
            f"""
            SELECT pp.*, ci.name AS city_name, cover.url AS cover_url,
                   (SELECT count(*) FROM mydb.procurement_project_files f
                     WHERE f.project_id = pp.id AND f.request_id IS NULL AND f.status = 'ready') AS files_count,
                   ARRAY(SELECT r.text FROM mydb.procurement_requests r
                         WHERE r.project_id = pp.id AND r.replaced_at IS NULL
                         ORDER BY r.sort_order, r.id LIMIT 3) AS request_previews,
                   (SELECT COALESCE(json_agg(json_build_object(
                               'text', top.text, 'offers_count', top.offers_count, 'selected', top.selected)
                               ORDER BY top.sort_order, top.id), '[]'::json)
                      FROM (SELECT r.id, r.sort_order, r.text, rs.offers_count, rs.selected
                              FROM mydb.procurement_requests r
                              CROSS JOIN LATERAL ({_REQUEST_OFFER_STATS_SQL}) rs
                             WHERE r.project_id = pp.id AND r.replaced_at IS NULL
                             ORDER BY r.sort_order, r.id LIMIT 3) top) AS request_summaries,
                   (SELECT count(*) FROM mydb.procurement_requests r
                     CROSS JOIN LATERAL ({_REQUEST_OFFER_STATS_SQL}) rs
                     WHERE r.project_id = pp.id AND r.replaced_at IS NULL AND rs.offers_count > 0
                   ) AS requests_with_offers_count,
                   (SELECT count(*) FROM mydb.procurement_requests r
                     WHERE r.project_id = pp.id AND r.replaced_at IS NULL) AS requests_count,
                   (SELECT count(*) FROM mydb.procurement_requests r
                     WHERE r.project_id = pp.id AND r.status = 'open') AS open_requests_count,
                   (SELECT count(DISTINCT v.company_id)
                      FROM mydb.procurement_request_views v
                      JOIN mydb.procurement_requests r ON r.id = v.request_id
                      WHERE r.project_id = pp.id) AS opened_count,
                   offers.selected_count, offers.responded_count, offers.offers_count,
                   fresh.new_offers_count, msgs.unread_messages_count,
                   GREATEST(msgs.last_message_at, offers.last_offer_at, pp.created_at) AS last_activity_at
            FROM mydb.procurement_projects pp
            LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
            LEFT JOIN LATERAL (
                SELECT COALESCE(f.thumbnail_url, f.url) AS url
                FROM mydb.procurement_project_files f
                WHERE f.project_id = pp.id AND f.request_id IS NULL
                  AND f.status = 'ready' AND f.kind = 'image'
                ORDER BY f.sort_order, f.id
                LIMIT 1
            ) cover ON true
            CROSS JOIN LATERAL (
                SELECT count(*) FILTER (WHERE o.status = 'accepted') AS selected_count,
                       count(DISTINCT o.company_id) AS responded_count,
                       count(*) FILTER (WHERE o.status <> 'rejected') AS offers_count,
                       max(o.updated_at) AS last_offer_at
                FROM mydb.procurement_offers o
                JOIN mydb.procurement_requests r ON r.id = o.request_id
                JOIN mydb.companies c ON c.id = o.company_id
                JOIN mydb.users cu ON cu.id = c.user_id
                WHERE r.project_id = pp.id AND r.replaced_at IS NULL AND cu.deleted_at IS NULL AND {_C_READY}
            ) offers
            CROSS JOIN LATERAL (SELECT COUNT(*) AS new_offers_count {_NEW_OFFERS_SQL} AND r.project_id = pp.id) fresh
            CROSS JOIN LATERAL (
                SELECT COUNT(*) FILTER (WHERE m.sender_role = 'company' AND m.read_at IS NULL) AS unread_messages_count,
                       MAX(m.created_at) FILTER (WHERE m.sender_role = 'company') AS last_message_at
                FROM mydb.procurement_request_messages m
                JOIN mydb.procurement_requests r ON r.id = m.request_id
                WHERE r.project_id = pp.id
            ) msgs
            WHERE {where}
            -- Сначала проекты, где есть непрочитанное (новые предложения или сообщения компаний),
            -- затем по последнему событию от компаний: тихий проект не заслоняет живой.
            ORDER BY (fresh.new_offers_count + msgs.unread_messages_count > 0) DESC,
                     GREATEST(msgs.last_message_at, offers.last_offer_at, pp.created_at) DESC, pp.id DESC
            OFFSET ${len(params) + 1} LIMIT ${len(params) + 2}
            """,
            *params,
            offset,
            limit,
        )
        total = await ex.fetchval(f"SELECT COUNT(*) FROM mydb.procurement_projects pp WHERE {where}", *params)
        reach = await self.project_reach([r["id"] for r in rows], conn)
        return [dict(r) | {"companies_count": reach.get(r["id"], 0)} for r in rows], int(total or 0)

    async def project_reach(self, project_ids: list[int], conn: asyncpg.Connection | None = None) -> dict[int, int]:
        """Уникальные компании с доступом к открытым заявкам каждого проекта."""
        if not project_ids:
            return {}
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT r.project_id, count(DISTINCT c.id)::int AS companies_count
            {_VISIBLE_COMPANIES_SQL}
              AND r.project_id = ANY($1::bigint[]) AND r.status = 'open'
            GROUP BY r.project_id
            """,
            project_ids,
        )
        return {r["project_id"]: r["companies_count"] for r in rows}

    async def count_project_views(self, project_id: int) -> int:
        return await self.pool.fetchval(
            """
            SELECT count(DISTINCT v.company_id)
            FROM mydb.procurement_request_views v
            JOIN mydb.procurement_requests r ON r.id = v.request_id
            WHERE r.project_id = $1
            """,
            project_id,
        )

    async def count_new_offers_for_specialist(self, specialist_id: int, conn: asyncpg.Connection | None = None) -> int:
        """Счётчик меню дизайнера: новые предложения плюс ветки с непрочитанным ответом компании."""
        value = await (conn or self.pool).fetchval(
            f"""
            SELECT (SELECT COUNT(*) {_NEW_OFFERS_SQL}
                      AND EXISTS (
                          SELECT 1 FROM mydb.procurement_projects pp
                          WHERE pp.id = r.project_id AND pp.specialist_id = $1
                            AND pp.status = 'active' AND pp.deleted_at IS NULL))
                 + (SELECT COUNT(DISTINCT (m.request_id, m.company_id))
                      FROM mydb.procurement_request_messages m
                      JOIN mydb.procurement_requests r ON r.id = m.request_id
                      JOIN mydb.procurement_projects pp ON pp.id = r.project_id
                      WHERE pp.specialist_id = $1 AND pp.status = 'active' AND pp.deleted_at IS NULL
                        AND m.sender_role = 'company' AND m.read_at IS NULL)
            """,
            specialist_id,
        )
        return int(value or 0)

    async def update_project(
        self, project_id: int, specialist_id: int, fields: dict, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        set_sql, values = _dynamic_set(fields, _PROJECT_FIELDS, 3)
        if not set_sql:
            return await self.get_project(project_id, specialist_id, conn)
        row = await (conn or self.pool).fetchrow(
            f"""
            UPDATE mydb.procurement_projects
            SET {set_sql}, updated_at = now()
            WHERE id = $1 AND specialist_id = $2 AND deleted_at IS NULL
            RETURNING *
            """,
            project_id,
            specialist_id,
            *values,
        )
        return _row(row)

    async def set_project_status(
        self, project_id: int, specialist_id: int, status: str, conn: asyncpg.Connection | None = None
    ) -> bool:
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_projects SET status = $3, updated_at = now()
            WHERE id = $1 AND specialist_id = $2 AND deleted_at IS NULL
            """,
            project_id,
            specialist_id,
            status,
        )
        return _count(tag) > 0

    async def soft_delete_project(
        self, project_id: int, specialist_id: int, conn: asyncpg.Connection | None = None
    ) -> bool:
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_projects SET deleted_at = now(), updated_at = now()
            WHERE id = $1 AND specialist_id = $2 AND deleted_at IS NULL
            """,
            project_id,
            specialist_id,
        )
        return _count(tag) > 0

    async def cancel_project_requests(self, project_id: int, conn: asyncpg.Connection | None = None) -> list[int]:
        rows = await (conn or self.pool).fetch(
            """
            UPDATE mydb.procurement_requests
            SET status = 'cancelled', closed_at = COALESCE(closed_at, now()), updated_at = now()
            WHERE project_id = $1 AND status <> 'cancelled'
            RETURNING id
            """,
            project_id,
        )
        return [r["id"] for r in rows]

    async def lock_project_status(self, project_id: int, specialist_id: int, conn: asyncpg.Connection) -> str | None:
        """Статус живого проекта владельца под FOR UPDATE до конца транзакции; None — проекта нет.

        Архив и удаление меняют строку проекта первым шагом: заявка, созданная под этой
        блокировкой, либо увидит архив, либо попадёт под их отмену открытых заявок.
        """
        return await conn.fetchval(
            """
            SELECT status FROM mydb.procurement_projects
            WHERE id = $1 AND specialist_id = $2 AND deleted_at IS NULL
            FOR UPDATE
            """,
            project_id,
            specialist_id,
        )

    # ------------------------------------------------------------------
    # Файлы проекта
    # ------------------------------------------------------------------
    # Область файла: request_id None — общий файл проекта, иначе файл одной заявки.
    # `IS NOT DISTINCT FROM` сравнивает и NULL: общий список не захватывает файлы заявок.

    async def attach_files(
        self,
        project_id: int,
        request_id: int | None,
        files: list[dict],
        *,
        max_files: int,
        conn: asyncpg.Connection | None = None,
    ) -> list[dict] | None:
        """Привязать загруженные заранее файлы в конец списка; None — не влезают в `max_files`.

        Всё или ничего. Строка проекта блокируется отдельным запросом, а не CTE внутри
        INSERT: снимок одного запроса взят до ожидания блокировки, и счёт в нём не увидел бы
        файлов соседа. С `conn` работает в транзакции вызывающего (создание заявки).
        """
        if conn is None:
            async with self.pool.acquire() as own, own.transaction():
                return await self.attach_files(project_id, request_id, files, max_files=max_files, conn=own)
        await conn.execute("SELECT 1 FROM mydb.procurement_projects WHERE id = $1 FOR NO KEY UPDATE", project_id)
        taken = await conn.fetchrow(
            """
            SELECT COUNT(*) AS n, COALESCE(MAX(sort_order), -1) AS last
            FROM mydb.procurement_project_files
            WHERE project_id = $1 AND request_id IS NOT DISTINCT FROM $2
            """,
            project_id,
            request_id,
        )
        if taken["n"] + len(files) > max_files:
            return None
        rows = await conn.fetch(
            """
            INSERT INTO mydb.procurement_project_files
                (project_id, request_id, url, thumbnail_url, kind, status, original_name, size_bytes, sort_order)
            SELECT $1, $2, f.url, f.thumb, f.kind, 'ready', f.name, f.size, $3 + f.ord
            FROM unnest($4::text[], $5::text[], $6::text[], $7::text[], $8::bigint[])
                 WITH ORDINALITY AS f(url, thumb, kind, name, size, ord)
            ORDER BY f.ord
            RETURNING *
            """,
            project_id,
            request_id,
            int(taken["last"]),
            [f["url"] for f in files],
            [f.get("thumbnail_url") for f in files],
            [f["kind"] for f in files],
            [f["original_name"] for f in files],
            [int(f["size_bytes"]) for f in files],
        )
        return sorted((dict(r) for r in rows), key=lambda r: r["sort_order"])

    async def list_files(
        self,
        project_id: int,
        request_id: int | None = None,
        *,
        ready_only: bool = False,
        conn: asyncpg.Connection | None = None,
    ) -> list[dict]:
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT * FROM mydb.procurement_project_files
            WHERE project_id = $1 AND request_id IS NOT DISTINCT FROM $2
              {"AND status = 'ready'" if ready_only else ""}
            ORDER BY sort_order, id
            """,
            project_id,
            request_id,
        )
        return [dict(r) for r in rows]

    async def count_project_files(self, project_id: int, conn: asyncpg.Connection | None = None) -> int:
        """Готовые общие файлы проекта — «ещё N файлов проекта» на экране заявки."""
        value = await (conn or self.pool).fetchval(
            """
            SELECT COUNT(*) FROM mydb.procurement_project_files
            WHERE project_id = $1 AND request_id IS NULL AND status = 'ready'
            """,
            project_id,
        )
        return int(value or 0)

    async def delete_file(
        self, file_id: int, project_id: int, request_id: int | None = None, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        row = await (conn or self.pool).fetchrow(
            """
            DELETE FROM mydb.procurement_project_files
            WHERE id = $1 AND project_id = $2 AND request_id IS NOT DISTINCT FROM $3
            RETURNING url, thumbnail_url
            """,
            file_id,
            project_id,
            request_id,
        )
        return _row(row)

    async def reorder_files(
        self,
        project_id: int,
        file_ids: list[int],
        request_id: int | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> None:
        await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_project_files f SET sort_order = v.ord
            FROM unnest($2::bigint[]) WITH ORDINALITY AS v(id, ord)
            WHERE f.id = v.id AND f.project_id = $1 AND f.request_id IS NOT DISTINCT FROM $3
            """,
            project_id,
            file_ids,
            request_id,
        )

    async def list_stale_pending_files(
        self, older_than_seconds: int, conn: asyncpg.Connection | None = None
    ) -> list[dict]:
        rows = await (conn or self.pool).fetch(
            """
            SELECT id, project_id, url, thumbnail_url
            FROM mydb.procurement_project_files
            WHERE status = 'pending' AND created_at < now() - make_interval(secs => $1)
            ORDER BY created_at
            LIMIT 500
            """,
            float(older_than_seconds),
        )
        return [dict(r) for r in rows]

    async def delete_pending_file(self, file_id: int, conn: asyncpg.Connection | None = None) -> bool:
        """Снять строку, только пока она pending. False — её уже подтвердили, файл трогать нельзя."""
        tag = await (conn or self.pool).execute(
            "DELETE FROM mydb.procurement_project_files WHERE id = $1 AND status = 'pending'", file_id
        )
        return _count(tag) > 0

    # ------------------------------------------------------------------
    # Заявки (дизайнер)
    # ------------------------------------------------------------------
    async def create_request(self, project_id: int, data: dict, conn: asyncpg.Connection) -> dict:
        row = await conn.fetchrow(
            """
            INSERT INTO mydb.procurement_requests
                (project_id, title, text, budget_kopecks, deadline, category_id, category_source, title_source,
                 sort_order)
            VALUES ($1, left($2, 120), $2, $3, $4, $5, $6, 'designer',
                    (SELECT COALESCE(max(sort_order), -1) + 1 FROM mydb.procurement_requests WHERE project_id = $1))
            RETURNING *
            """,
            project_id,
            data["text"],
            data.get("budget_kopecks"),
            data.get("deadline"),
            data["category_id"],
            data["category_source"],
        )
        return dict(row)

    async def list_project_requests(self, project_id: int, conn=None) -> list[dict]:
        rows = await (conn or self.pool).fetch(
            """
            SELECT r.*, mydb.live_category_id(r.category_id) AS live_category_id, c.name AS category_name
            FROM mydb.procurement_requests r
            LEFT JOIN mydb.categories c ON c.id = mydb.live_category_id(r.category_id)
            WHERE r.project_id = $1 ORDER BY r.sort_order, r.id
            """,
            project_id,
        )
        return [dict(row) for row in rows]

    async def lock_request(self, request_id: int, project_id: int, conn) -> dict | None:
        return _row(
            await conn.fetchrow(
                "SELECT * FROM mydb.procurement_requests WHERE id = $1 AND project_id = $2 FOR UPDATE",
                request_id,
                project_id,
            )
        )

    async def set_requests_archived(self, project_id: int, archived: bool, conn) -> list[int]:
        if archived:
            update = "status = 'closed', closed_at = now(), closed_by_project = true"
            where = "status = 'open'"
        else:
            update = "status = 'open', closed_at = NULL, closed_by_project = false, notified_at = NULL"
            where = "closed_by_project"
        rows = await conn.fetch(
            f"UPDATE mydb.procurement_requests SET {update}, updated_at = now() "
            f"WHERE project_id = $1 AND {where} RETURNING id",
            project_id,
        )
        return [r["id"] for r in rows]

    async def get_request_project_id(
        self, request_id: int, specialist_id: int, conn: asyncpg.Connection | None = None
    ) -> int | None:
        return await (conn or self.pool).fetchval(
            """
            SELECT pp.id FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            WHERE r.id = $1 AND pp.specialist_id = $2 AND pp.deleted_at IS NULL
            """,
            request_id,
            specialist_id,
        )

    async def update_request(
        self, request_id: int, fields: dict, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        set_sql, values = _dynamic_set(fields, _REQUEST_FIELDS, 2)
        if not set_sql:
            return None
        row = await (conn or self.pool).fetchrow(
            f"""
            UPDATE mydb.procurement_requests
            SET {set_sql}, content_updated_at = now(), notified_at = NULL, updated_at = now()
            WHERE id = $1 RETURNING *
            """,
            request_id,
            *values,
        )
        return _row(row)

    async def request_has_offers(self, request_id: int, conn: asyncpg.Connection | None = None) -> bool:
        """Есть ли строки предложений любого статуса."""
        value = await (conn or self.pool).fetchval(
            "SELECT EXISTS (SELECT 1 FROM mydb.procurement_offers WHERE request_id = $1)", request_id
        )
        return bool(value)

    async def touch_viewed(self, request_id: int, seen_until: datetime, conn: asyncpg.Connection | None = None) -> None:
        """Сдвинуть отметку до updated_at последнего показанного предложения.

        Не now(): предложение, пришедшее после чтения, иначе считалось бы просмотренным. GREATEST —
        из двух параллельных чтений отставшее не отодвигает отметку назад.
        """
        await (conn or self.pool).execute(
            "UPDATE mydb.procurement_requests SET viewed_at = GREATEST(viewed_at, $2) WHERE id = $1",
            request_id,
            seen_until,
        )

    async def close_request(self, request_id: int, conn: asyncpg.Connection | None = None) -> bool:
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_requests
            SET status = 'closed', closed_at = now(), updated_at = now()
            WHERE id = $1 AND status = 'open'
            """,
            request_id,
        )
        return _count(tag) > 0

    async def reopen_request(self, request_id: int, conn: asyncpg.Connection | None = None) -> bool:
        """Открыть закрытый проект снова. Отменённый (проект удалён) не открывается."""
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_requests
            SET status = 'open', closed_at = NULL, notified_at = NULL, updated_at = now()
            WHERE id = $1 AND status = 'closed' AND replaced_at IS NULL
            """,
            request_id,
        )
        return _count(tag) > 0

    async def count_request_views(self, request_id: int, conn: asyncpg.Connection | None = None) -> int:
        """Сколько компаний открыли проект."""
        value = await (conn or self.pool).fetchval(
            "SELECT COUNT(*) FROM mydb.procurement_request_views WHERE request_id = $1", request_id
        )
        return int(value or 0)

    # ------------------------------------------------------------------
    # Позиции
    # ------------------------------------------------------------------
    async def replace_request(self, request_id: int, expected_updated_at: datetime, conn) -> bool:
        tag = await conn.execute(
            """
            UPDATE mydb.procurement_requests SET status = 'closed', closed_at = now(),
                replaced_at = now(), updated_at = now()
            WHERE id = $1 AND updated_at = $2 AND status = 'open' AND replaced_at IS NULL
            """,
            request_id,
            expected_updated_at,
        )
        return _count(tag) > 0

    async def inherit_notified(self, source_id: int, target_ids: list[int], conn) -> None:
        """Части разделённой заявки считаются уже разосланными тем, кто получил исходную.

        Разделение — правка дизайнера, а не новая заявка: без этого каждая компания категории
        получила бы «Новая заявка» по каждой части. Новым адресатам (другая категория части)
        рассылка уйдёт как обычно: их строк здесь нет.
        """
        if not target_ids:
            return
        await conn.execute(
            """
            INSERT INTO mydb.procurement_request_notified
                (request_id, company_id, notified_at, email_status, email_error, email_at, email_message_id)
            SELECT t.id, n.company_id, n.notified_at, n.email_status, n.email_error, n.email_at, n.email_message_id
            FROM mydb.procurement_request_notified n
            CROSS JOIN unnest($2::bigint[]) AS t(id)
            WHERE n.request_id = $1
            ON CONFLICT DO NOTHING
            """,
            source_id,
            target_ids,
        )

    async def delete_request(self, request_id: int, conn) -> None:
        await conn.execute("DELETE FROM mydb.procurement_requests WHERE id = $1", request_id)

    async def get_request_for_categorization(
        self, request_id: int, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        row = await (conn or self.pool).fetchrow(
            """
            SELECT r.id, r.text, r.category_source, r.category_attempts, pp.specialist_id
            FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            WHERE r.id = $1 AND r.status = 'open' AND pp.deleted_at IS NULL
            """,
            request_id,
        )
        return _row(row)

    async def set_request_category(
        self, request_id: int, category_id: int, attempts: int, conn: asyncpg.Connection | None = None
    ) -> bool:
        """Категория от нейросети: только поверх pending. Выбор дизайнера она не перетирает, а из
        двух параллельных проходов выигрывает первый (второй получит False и никого не уведомит)."""
        updated = await (conn or self.pool).fetchval(
            """
            UPDATE mydb.procurement_requests
            SET category_id = $2, category_source = 'ai', category_attempts = $3,
                content_updated_at = now(), notified_at = NULL, updated_at = now()
            WHERE id = $1 AND status = 'open' AND category_source = 'pending'
            RETURNING id
            """,
            request_id,
            category_id,
            attempts,
        )
        return updated is not None

    async def mark_request_category_failed(
        self, request_id: int, attempts: int, conn: asyncpg.Connection | None = None
    ) -> bool:
        """True — записал этот проход; False — заявку уже обработал дизайнер или другой проход."""
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_requests
            SET category_source = 'failed', category_attempts = $2
            WHERE id = $1 AND status = 'open' AND category_source = 'pending'
            """,
            request_id,
            attempts,
        )
        return _count(tag) > 0

    async def list_pending_request_ids(
        self,
        older_than_seconds: int,
        max_attempts: int = MAX_CATEGORY_ATTEMPTS,
        conn: asyncpg.Connection | None = None,
    ) -> list[int]:
        rows = await (conn or self.pool).fetch(
            """
            SELECT r.id
            FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            WHERE r.category_source = 'pending' AND r.closed_at IS NULL
              AND r.status = 'open' AND pp.deleted_at IS NULL
              AND r.created_at < now() - make_interval(secs => $1)
              AND r.category_attempts < $2
            ORDER BY r.created_at
            LIMIT 200
            """,
            float(older_than_seconds),
            max_attempts,
        )
        return [r["id"] for r in rows]

    async def list_unnotified_request_ids(
        self, older_than_seconds: int, conn: asyncpg.Connection | None = None
    ) -> list[int]:
        """Догоняющая рассылка открытых заявок после сбоя или перезапуска."""
        rows = await (conn or self.pool).fetch(
            """
            SELECT r.id
            FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            WHERE r.status = 'open' AND pp.deleted_at IS NULL
              AND r.updated_at < now() - make_interval(secs => $1)
              AND r.notified_at IS NULL AND r.category_id IS NOT NULL
            ORDER BY r.updated_at
            LIMIT 200
            """,
            float(older_than_seconds),
        )
        return [r["id"] for r in rows]

    async def claim_recipients(self, request_id: int, company_ids: list[int], updated_at: datetime) -> list[int]:
        """Забрать рассылку заявки: возвращает компании, которым она ещё не уходила.

        notified_at ставится и при пустом списке, иначе catch_up ходил бы по заявке вечно.
        Закрытая заявка никому не рассылается.
        """
        async with self.pool.acquire() as conn, conn.transaction():
            is_open = await conn.fetchval(
                """
                UPDATE mydb.procurement_requests SET notified_at = COALESCE(notified_at, now())
                WHERE id = $1 AND status = 'open' AND updated_at = $2
                RETURNING id
                """,
                request_id,
                updated_at,
            )
            if is_open is None or not company_ids:
                return []
            rows = await conn.fetch(
                f"""
                INSERT INTO mydb.procurement_request_notified (request_id, company_id)
                SELECT r.id, c.id {_VISIBLE_COMPANIES_SQL}
                AND r.id = $1 AND c.id = ANY($2::integer[])
                ON CONFLICT DO NOTHING
                RETURNING company_id
                """,
                request_id,
                company_ids,
            )
        return [r["company_id"] for r in rows]

    async def record_email_results(
        self, request_id: int, results: list[tuple[int, str, str | None, str | None]]
    ) -> None:
        """Итог письма о новой заявке по каждой компании.

        Строка — `(company_id, email_status, email_error, message_id)`. Одним запросом на
        рассылку, только в строки захвата этой заявки. Отказ приходит позже, отдельным
        проходом (`mark_email_bounced`), и находит строку по `message_id`.
        """
        if not results:
            return
        await self.pool.execute(
            """
            UPDATE mydb.procurement_request_notified n
            SET email_status = r.status, email_error = r.error, email_message_id = r.message_id,
                email_at = now()
            FROM unnest($2::integer[], $3::text[], $4::text[], $5::text[]) AS r(company_id, status, error, message_id)
            WHERE n.request_id = $1 AND n.company_id = r.company_id
            """,
            request_id,
            [r[0] for r in results],
            [r[1] for r in results],
            [r[2] for r in results],
            [r[3] for r in results],
        )

    async def mark_email_bounced(self, message_id: str, reason: str) -> int:
        """Отказ доставки по Message-ID письма о заявке. Возвращает число найденных строк."""
        result = await self.pool.execute(
            """
            UPDATE mydb.procurement_request_notified
            SET email_status = 'bounced', email_error = $2
            WHERE email_message_id = $1
            """,
            message_id,
            reason,
        )
        return int(result.split()[-1]) if result else 0

    async def list_offers_for_request(self, request_id: int, conn: asyncpg.Connection | None = None) -> list[dict]:
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT o.*, c.name, COALESCE(c.logo_thumbnail, c.logo) AS logo_url
            FROM mydb.procurement_offers o
            JOIN mydb.companies c ON c.id = o.company_id
            JOIN mydb.users cu ON cu.id = c.user_id
            WHERE o.request_id = $1
              AND cu.deleted_at IS NULL
              AND {_C_READY}
            ORDER BY o.updated_at DESC, o.id DESC
            """,
            request_id,
        )
        return [dict(r) for r in rows]

    async def list_offer_items(self, offer_ids: list[int], conn: asyncpg.Connection | None = None) -> list[dict]:
        if not offer_ids:
            return []
        rows = await (conn or self.pool).fetch(
            """
            SELECT oi.*, COALESCE(oi.custom_name, p.name) AS name,
                   img.image_url,
                   (p.price * 100)::bigint AS catalog_price_kopecks,
                   -- Своя позиция не снимается с публикации: её нет в каталоге.
                   (oi.product_id IS NULL
                    OR (p.is_published AND p.deleted_at IS NULL AND pg.deleted_at IS NULL
                        AND pg.category_id IS NOT NULL)) AS is_live
            FROM mydb.procurement_offer_items oi
            LEFT JOIN mydb.products p ON p.id = oi.product_id
            LEFT JOIN mydb.productgroup pg ON pg.id = p.group_id
            LEFT JOIN LATERAL (
                SELECT COALESCE(pi.thumbnail_url, pi.image_url) AS image_url
                FROM mydb.product_images pi
                WHERE pi.product_id = p.id
                ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
                LIMIT 1
            ) img ON true
            WHERE oi.offer_id = ANY($1::bigint[])
            ORDER BY oi.offer_id, oi.sort_order, oi.id
            """,
            offer_ids,
        )
        return [dict(r) for r in rows]

    async def get_offer_for_designer(
        self, offer_id: int, specialist_id: int, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        row = await (conn or self.pool).fetchrow(
            f"""
            SELECT o.*, r.id AS request_id, r.status AS request_status, r.project_id,
                   c.name AS company_name, c.user_id AS company_owner_user_id
            FROM mydb.procurement_offers o
            JOIN mydb.procurement_requests r ON r.id = o.request_id
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            JOIN mydb.companies c ON c.id = o.company_id
            JOIN mydb.users cu ON cu.id = c.user_id
            WHERE o.id = $1 AND pp.specialist_id = $2 AND pp.deleted_at IS NULL
              AND cu.deleted_at IS NULL AND {_C_READY}
            """,
            offer_id,
            specialist_id,
        )
        return _row(row)

    async def set_offer_status(self, offer_id: int, status: str, conn: asyncpg.Connection | None = None) -> bool:
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_offers
            SET status = $2,
                rejected_at = CASE WHEN $2 = 'rejected' THEN now() ELSE NULL END
            WHERE id = $1 AND status <> 'accepted'
              AND EXISTS (SELECT 1 FROM mydb.procurement_requests r
                          WHERE r.id = request_id AND r.status = 'open' FOR SHARE OF r)
            """,
            offer_id,
            status,
        )
        return _count(tag) > 0

    async def accept_offer(self, offer_id: int, request_id: int, snapshot: dict, updated_at: datetime) -> str:
        """Выбрать предложение: пишет снимок на само предложение, проект остаётся открытым.

        Выбрать можно несколько предложений проекта. `updated_at` — значение, с которого снят
        `snapshot`: компания могла переписать предложение после чтения, и тогда снимок разошёлся
        бы с товарами.

        Возвращает "accepted", "closed" (проект закрыт или удалён), "rejected" (предложение
        отклонено: сначала его нужно вернуть), "changed" (предложение изменилось после чтения),
        "already" (уже выбрано) или "missing".
        """
        async with self.pool.acquire() as conn, conn.transaction():
            status = await conn.fetchval(
                "SELECT status FROM mydb.procurement_requests WHERE id = $1 FOR SHARE", request_id
            )
            if status != "open":
                return "closed"
            tag = await conn.execute(
                """
                UPDATE mydb.procurement_offers
                SET status = 'accepted', accepted_at = now(), accepted_snapshot = $4::jsonb
                WHERE id = $1 AND request_id = $2 AND status = 'sent' AND updated_at = $3
                """,
                offer_id,
                request_id,
                updated_at,
                snapshot,  # кодек jsonb в init_db сам делает json.dumps; строка легла бы скаляром
            )
            if _count(tag) == 0:
                offer_status = await conn.fetchval(
                    "SELECT status FROM mydb.procurement_offers WHERE id = $1 AND request_id = $2",
                    offer_id,
                    request_id,
                )
                return {"rejected": "rejected", "sent": "changed", "accepted": "already"}.get(offer_status, "missing")
        return "accepted"

    async def unaccept_offer(self, offer_id: int, conn: asyncpg.Connection | None = None) -> bool:
        """Снять выбор, пока проект открыт: предложение снова «отправлено»."""
        tag = await (conn or self.pool).execute(
            """
            UPDATE mydb.procurement_offers
            SET status = 'sent', accepted_at = NULL, accepted_snapshot = NULL
            WHERE id = $1 AND status = 'accepted'
              AND EXISTS (SELECT 1 FROM mydb.procurement_requests r
                          WHERE r.id = request_id AND r.status = 'open' FOR SHARE OF r)
            """,
            offer_id,
        )
        return _count(tag) > 0

    # ------------------------------------------------------------------
    # Компания: заявки через формулу видимости
    # ------------------------------------------------------------------
    async def list_requests_for_company(
        self,
        company_id: int,
        tab: str,
        q: str | None,
        sort: str,
        offset: int,
        limit: int,
        conn: asyncpg.Connection | None = None,
        *,
        category_id: int | None = None,
    ) -> tuple[list[dict], int]:
        if tab not in _TAB_CONDITIONS:
            raise ValueError(f"Неизвестная вкладка: {tab}")
        order_by = _SORTS.get(sort, _SORTS["new"])
        if sort not in ("deadline", "budget"):
            # Последняя активность учитывает переписку и изменения самой заявки.
            order_by = "last_activity_at DESC, r.id DESC"
        ex = conn or self.pool

        where_sql, params = _company_list_where(company_id, tab, q, category_id)

        rows = await ex.fetch(
            f"""
            SELECT r.id, COALESCE(r.budget_kopecks, pp.budget_kopecks) AS budget_kopecks,
                   COALESCE(r.deadline, pp.deadline) AS deadline,
                   r.status, r.created_at, r.closed_at,
                   r.text, mydb.live_category_id(r.category_id) AS category_id, cat.name AS category_name,
                   ci.name AS city_name, sp.full_name AS designer_name,
                   COALESCE(sp.avatar_thumbnail, sp.avatar) AS designer_avatar_url,
                   GREATEST(r.created_at, r.content_updated_at, r.closed_at, o.updated_at, o.accepted_at, lm.created_at) AS last_activity_at,
                   LEFT(lm.text, 180) AS last_message_preview,
                   (o.status = 'accepted' AND NOT EXISTS (
                       SELECT 1 FROM mydb.procurement_request_views cv
                       WHERE cv.request_id = r.id AND cv.company_id = $1
                         AND cv.viewed_at >= COALESCE(o.accepted_at, o.updated_at)
                   )) IS TRUE AS needs_attention,
                   (SELECT COUNT(*) FROM mydb.procurement_project_files pf
                    WHERE pf.project_id = r.project_id AND pf.request_id IS NULL
                      AND pf.status = 'ready')::int AS files_count,
                   o.id AS my_offer_id,
                   o.status AS my_offer_status,
                   {_CHANGED_SINCE_OFFER_SQL} AS changed_since_offer,
                   {_UNREAD_FOR_COMPANY_SQL} AS is_unread,
                   {_COMPANY_UNREAD_MESSAGES_SQL}::int AS unread_messages_count,
                   (SELECT COUNT(*) FROM mydb.procurement_offers po
                    WHERE po.request_id = r.id
                      AND po.status NOT IN ('withdrawn'))::int AS offers_count,
                   why.catalog_products AS match_catalog_products,
                   why.direction_title AS match_direction_title
            {REQUEST_FROM_SQL}
            LEFT JOIN mydb.categories cat ON cat.id = mydb.live_category_id(r.category_id)
            LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
            LEFT JOIN mydb.procurement_offers o ON o.request_id = r.id AND o.company_id = $1
            {_MATCH_REASON_LATERAL_SQL.format(company="$1")}
            LEFT JOIN LATERAL (
                SELECT m.created_at, m.text FROM mydb.procurement_request_messages m
                WHERE m.request_id = r.id AND m.company_id = $1 ORDER BY m.id DESC LIMIT 1
            ) lm ON true
            WHERE {where_sql}
            ORDER BY {order_by}
            OFFSET ${len(params) + 1} LIMIT ${len(params) + 2}
            """,
            *params,
            offset,
            limit,
        )
        total = await ex.fetchval(
            f"SELECT COUNT(*) {REQUEST_FROM_SQL} WHERE {where_sql}",
            *params,
        )
        return [dict(r) for r in rows], int(total or 0)

    async def list_company_request_categories(self, company_id: int, tab: str, q: str | None) -> list[dict]:
        where_sql, params = _company_list_where(company_id, tab, q)
        rows = await self.pool.fetch(
            f"""
            SELECT DISTINCT cat.id, cat.name {REQUEST_FROM_SQL}
            JOIN mydb.categories cat ON cat.id = mydb.live_category_id(r.category_id)
            WHERE {where_sql}
            ORDER BY cat.name, cat.id
            """,
            *params,
        )
        return [dict(row) for row in rows]

    async def count_tabs_for_company(self, company_id: int, conn: asyncpg.Connection | None = None) -> dict:
        """Сколько видимых компании заявок на каждой вкладке, без поиска и категории: подписи вкладок."""
        columns = ", ".join(
            f"COUNT(*) FILTER (WHERE {condition})::int AS {tab}" for tab, condition in _TAB_CONDITIONS.items()
        )
        unread = f"({_COMPANY_UNREAD_MESSAGES_SQL} > 0)"
        unread_columns = ", ".join(
            f"COUNT(*) FILTER (WHERE ({condition}) AND {unread})::int AS unread_{tab}"
            for tab, condition in _TAB_CONDITIONS.items()
        )
        row = await (conn or self.pool).fetchrow(
            f"""
            SELECT {columns}, {unread_columns}, COUNT(*) FILTER (WHERE {unread})::int AS unread_chat_count, (
                SELECT jsonb_build_object('request_id', r.id, 'designer', sp.full_name,
                                          'text', LEFT(m.text, 180))
                {REQUEST_FROM_SQL}
                JOIN mydb.procurement_request_messages m ON m.request_id = r.id
                WHERE m.company_id = $1 AND m.sender_role = 'designer' AND m.read_at IS NULL
                  AND ({VISIBLE_TO_COMPANY_SQL.format(company="$1")})
                ORDER BY m.id DESC LIMIT 1
            ) AS unread_message {REQUEST_FROM_SQL}
            WHERE ({VISIBLE_TO_COMPANY_SQL.format(company="$1")})
            """,
            company_id,
        )
        counts = {tab: int((row or {}).get(tab) or 0) for tab in _TAB_CONDITIONS}
        counts["unread_chats"] = {
            tab: int((row or {}).get(f"unread_{tab}") or 0) for tab in _TAB_CONDITIONS
        }
        counts["unread_chat_count"] = int((row or {}).get("unread_chat_count") or 0)
        if row and row.get("unread_message"):
            return {**counts, "unread_message": row["unread_message"]}
        return counts

    async def count_new_for_company(self, company_id: int, conn: asyncpg.Connection | None = None) -> int:
        value = await (conn or self.pool).fetchval(
            f"""
            SELECT COUNT(*) {REQUEST_FROM_SQL}
            WHERE ({VISIBLE_TO_COMPANY_SQL.format(company="$1")})
              AND {_COMPANY_UNREAD_MESSAGES_SQL} > 0
            """,
            company_id,
        )
        return int(value or 0)

    async def mark_company_chats_read(self, company_id: int) -> None:
        await self.pool.execute(
            f"""
            UPDATE mydb.procurement_request_messages AS m
            SET read_at = now()
            WHERE m.company_id = $1 AND m.sender_role = 'designer' AND m.read_at IS NULL
              AND EXISTS (
                SELECT 1 {REQUEST_FROM_SQL}
                WHERE r.id = m.request_id AND ({VISIBLE_TO_COMPANY_SQL.format(company="$1")})
              )
            """,
            company_id,
        )

    async def mark_company_chat_read(self, company_id: int, request_id: int, through_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE mydb.procurement_request_messages
            SET read_at = now()
            WHERE company_id = $1 AND request_id = $2 AND sender_role = 'designer'
              AND read_at IS NULL AND id <= $3
            """,
            company_id, request_id, through_id,
        )

    async def mark_viewed_by_company(
        self,
        request_id: int,
        company_id: int,
        seen_at: datetime,
        source: str = "cabinet",
        conn: asyncpg.Connection | None = None,
    ) -> bool:
        """Компания открыла заявку. True — заявка была непрочитанной (число в меню сменилось).

        `seen_at` — версия заявки, которую компания прочитала (`content_at` карточки), а не
        `now()`: правка дизайнера, успевшая между чтением и отметкой, остаётся непрочитанной.
        `source` (`email|push|cabinet`) пишется только при первом открытии: вопрос «пришли ли
        по письму» — о первом визите, а повторные заходы из кабинета его не меняют.
        """
        row = await (conn or self.pool).fetchrow(
            """
            WITH prev AS (
                SELECT viewed_at FROM mydb.procurement_request_views
                WHERE request_id = $1 AND company_id = $2
            )
            INSERT INTO mydb.procurement_request_views
                (request_id, company_id, viewed_at, first_viewed_at, first_source)
            VALUES ($1, $2, $3, now(), $4)
            ON CONFLICT (request_id, company_id) DO UPDATE
                SET viewed_at = GREATEST(mydb.procurement_request_views.viewed_at, EXCLUDED.viewed_at)
            RETURNING (SELECT viewed_at FROM prev) AS prev_viewed_at,
                      (SELECT COALESCE(content_updated_at, created_at)
                       FROM mydb.procurement_requests WHERE id = $1) AS changed_at
            """,
            request_id,
            company_id,
            seen_at,
            source,
        )
        if row is None:
            return False
        return row["prev_viewed_at"] is None or row["prev_viewed_at"] < row["changed_at"]

    async def company_can_answer(self, company_id: int, conn: asyncpg.Connection | None = None) -> bool:
        """Компания допущена отвечать: опубликована и проверена (или в пилоте), владелец жив."""
        value = await (conn or self.pool).fetchval(
            f"""
            SELECT 1 FROM mydb.companies c
            JOIN mydb.users cu ON cu.id = c.user_id
            WHERE c.id = $1 AND cu.deleted_at IS NULL AND {company_ready_sql("c")}
            """,
            company_id,
        )
        return value is not None

    async def get_request_for_company(
        self, request_id: int, company_id: int, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        """Заявка и контакт в пределах доступа конкретной компании."""
        row = await (conn or self.pool).fetchrow(
            f"""
            SELECT r.id, r.project_id, COALESCE(r.budget_kopecks, pp.budget_kopecks) AS budget_kopecks,
                   COALESCE(r.deadline, pp.deadline) AS deadline,
                   r.status, r.created_at, r.closed_at,
                   r.text, mydb.live_category_id(r.category_id) AS category_id, cat.name AS category_name,
                   ci.name AS city_name,
                   sp.id AS specialist_id,
                   sp.full_name AS designer_name,
                   COALESCE(sp.avatar_thumbnail, sp.avatar) AS designer_avatar_url,
                   CASE WHEN o.status = 'accepted'
                        THEN COALESCE(pp.designer_phone, sp.phone_number) END AS designer_phone,
                   o.id AS my_offer_id,
                   o.status AS my_offer_status,
                   o.updated_at AS my_offer_updated_at,
                   o.accepted_at AS my_offer_accepted_at,
                   {_CHANGED_SINCE_OFFER_SQL} AS changed_since_offer,
                   {_UNREAD_FOR_COMPANY_SQL} AS is_unread,
                   (SELECT v.viewed_at FROM mydb.procurement_request_views v
                    WHERE v.request_id = r.id AND v.company_id = $1) AS my_viewed_at,
                   COALESCE(r.content_updated_at, r.created_at) AS content_at,
                   why.catalog_products AS match_catalog_products,
                   why.direction_title AS match_direction_title
            {REQUEST_FROM_SQL}
            LEFT JOIN mydb.categories cat ON cat.id = mydb.live_category_id(r.category_id)
            LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
            LEFT JOIN mydb.procurement_offers o ON o.request_id = r.id AND o.company_id = $1
            {_MATCH_REASON_LATERAL_SQL.format(company="$1")}
            WHERE r.id = $2 AND ({VISIBLE_TO_COMPANY_SQL.format(company="$1")})
            """,
            company_id,
            request_id,
        )
        return _row(row)

    async def get_company_offer(
        self, request_id: int, company_id: int, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        """Своё предложение компании, со статусом как есть."""
        row = await (conn or self.pool).fetchrow(
            f"""
            SELECT o.id, o.request_id, o.company_id,
                   o.status,
                   o.delivery_terms, o.service_terms, o.comment, o.terms, o.delivery_date,
                   o.manager_name, o.manager_phone,
                   o.reward_kind, o.reward_value, o.created_at, o.updated_at
            {REQUEST_FROM_SQL}
            JOIN mydb.procurement_offers o ON o.request_id = r.id AND o.company_id = $2
            WHERE r.id = $1 AND ({VISIBLE_TO_COMPANY_SQL.format(company="$2")})
            """,
            request_id,
            company_id,
        )
        return _row(row)

    async def upsert_offer(
        self,
        request_id: int,
        company_id: int,
        data: dict,
        items: list[dict],
    ) -> tuple[dict, str | None]:
        """Создать или переписать предложение. Возвращает (строка, прежний статус | None).

        Повторная отправка возвращает отклонённое предложение в «sent»: дизайнер увидит
        обновление. Выбранное остаётся выбранным: снимок выбора на нём уже записан, а правку
        дизайнер видит пометкой. В строке ответа `added_items` — в предложении появились товары,
        которых не было в прошлой версии (компания дополнила ответ).
        """
        async with self.pool.acquire() as conn, conn.transaction():
            status = await conn.fetchval(
                f"""
                SELECT r.status {REQUEST_FROM_SQL}
                WHERE r.id = $1 AND ({VISIBLE_TO_COMPANY_SQL.format(company="$2")})
                FOR SHARE OF r
                """,
                request_id,
                company_id,
            )
            if status != "open":
                raise RequestClosed()
            prev_status = await conn.fetchval(
                """
                SELECT status FROM mydb.procurement_offers
                WHERE request_id = $1 AND company_id = $2 FOR UPDATE
                """,
                request_id,
                company_id,
            )
            offer = await conn.fetchrow(
                """
                INSERT INTO mydb.procurement_offers
                    (request_id, company_id, delivery_terms, service_terms, comment,
                     manager_name, manager_phone, reward_kind, reward_value, terms, delivery_date)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                ON CONFLICT (request_id, company_id) DO UPDATE SET
                    delivery_terms = EXCLUDED.delivery_terms,
                    service_terms = EXCLUDED.service_terms,
                    comment = EXCLUDED.comment,
                    manager_name = EXCLUDED.manager_name,
                    manager_phone = EXCLUDED.manager_phone,
                    reward_kind = EXCLUDED.reward_kind,
                    reward_value = EXCLUDED.reward_value,
                    terms = EXCLUDED.terms,
                    delivery_date = EXCLUDED.delivery_date,
                    status = mydb.procurement_offers.status,
                    updated_at = now()
                RETURNING *, (xmax = 0) AS inserted
                """,
                request_id,
                company_id,
                data.get("delivery_terms"),
                data.get("service_terms"),
                data.get("comment"),
                data.get("manager_name"),
                data.get("manager_phone"),
                data.get("reward_kind"),
                data.get("reward_value"),
                data.get("terms"),
                data.get("delivery_date"),
            )
            offer_id = offer["id"]
            # Файлы прежних своих позиций — внутри транзакции: параллельное сохранение не спрячет их.
            replaced = await conn.fetch(
                "DELETE FROM mydb.procurement_offer_items WHERE offer_id = $1 RETURNING custom_files", offer_id
            )
            if items:
                await conn.execute(
                    """
                    INSERT INTO mydb.procurement_offer_items
                        (offer_id, product_id, price_kopecks, discount_kind, discount_value, sort_order,
                         custom_name, custom_description, custom_files, price_from)
                    SELECT $1, t.product_id, t.price_kopecks, t.discount_kind, t.discount_value, t.ord - 1,
                           t.custom_name, t.custom_description, COALESCE(t.custom_files::jsonb, '[]'::jsonb),
                           t.price_from
                    FROM unnest($2::integer[], $3::bigint[], $4::text[], $5::integer[],
                                $6::text[], $7::text[], $8::text[], $9::boolean[])
                         WITH ORDINALITY AS t(product_id, price_kopecks, discount_kind, discount_value,
                                              custom_name, custom_description, custom_files, price_from, ord)
                    """,
                    offer_id,
                    [i.get("product_id") for i in items],
                    [i.get("price_kopecks") for i in items],
                    [i.get("discount_kind") for i in items],
                    [i.get("discount_value") for i in items],
                    [i.get("custom_name") for i in items],
                    [i.get("custom_description") for i in items],
                    # Строкой, не списком: вложенный список asyncpg понял бы как второе измерение массива.
                    [json.dumps(i.get("custom_files") or [], ensure_ascii=False) for i in items],
                    [bool(i.get("price_from")) for i in items],
                )
            # Строка предложения под блокировкой до коммита: две правки не читают одну «последнюю».
            snapshot = build_snapshot(data, items)
            last = await self._last_revision(conn, request_id, company_id)
            kind = revision_kind(last, snapshot)
            if kind is not None:
                await self._add_revision(conn, request_id, company_id, kind, snapshot)
            if kind == "updated":
                await conn.execute(
                    """
                    INSERT INTO mydb.procurement_request_messages (request_id, company_id, sender_role, text)
                    VALUES ($1, $2, 'system', 'Предложение обновлено')
                    """,
                    request_id,
                    company_id,
                )
            refused = rejected_snapshot(prev_status, last)
            if refused is not None and same_offer(refused, snapshot) and prev_status is None:
                offer = await conn.fetchrow(
                    """
                    UPDATE mydb.procurement_offers SET status = 'rejected', rejected_at = now()
                    WHERE id = $1 RETURNING *, true AS inserted
                    """,
                    offer_id,
                )
            elif prev_status == "rejected" and (refused is None or not same_offer(refused, snapshot)):
                offer = await conn.fetchrow(
                    """
                    UPDATE mydb.procurement_offers SET status = 'sent', rejected_at = NULL
                    WHERE id = $1 RETURNING *, false AS inserted
                    """,
                    offer_id,
                )
            added_items = kind == "updated" and bool(
                {item_key(i) for i in snapshot["items"]} - {item_key(i) for i in last["snapshot"]["items"]}
            )
        result = dict(offer)
        result["added_items"] = added_items
        result["replaced_items"] = [dict(r) for r in replaced or []]
        inserted = result.pop("inserted", True)
        if not inserted and prev_status is None:
            # Проиграли гонку первого ответа: строку вставил параллельный запрос.
            # Прежний статус неизвестен, но «нового предложения» это уже не было.
            prev_status = "sent"
        return result, (None if inserted else prev_status)

    async def delete_offer(self, request_id: int, company_id: int) -> str:
        """Снять своё предложение, пока проект открыт. "deleted" | "missing" | "closed" | "accepted".

        Выбранное дизайнером не снимается: он на него уже рассчитывает.
        """
        async with self.pool.acquire() as conn, conn.transaction():
            # Сначала своё предложение: без него статус заявки не выдаётся.
            own = await conn.fetchval(
                "SELECT status FROM mydb.procurement_offers WHERE request_id = $1 AND company_id = $2",
                request_id,
                company_id,
            )
            if own is None:
                return "missing"
            status = await conn.fetchval(
                f"""
                SELECT r.status {REQUEST_FROM_SQL}
                WHERE r.id = $1 AND ({VISIBLE_TO_COMPANY_SQL.format(company="$2")})
                FOR SHARE OF r
                """,
                request_id,
                company_id,
            )
            if status != "open":
                return "closed"
            # Статус из самого DELETE: отказ, успевший между чтением и удалением, не теряется.
            own = await conn.fetchval(
                """
                DELETE FROM mydb.procurement_offers
                WHERE request_id = $1 AND company_id = $2 AND status <> 'accepted'
                RETURNING status
                """,
                request_id,
                company_id,
            )
            if own is None:
                return "accepted"
            # Снимок повторяется: повторная отправка сравнится с тем, что было до снятия.
            last = await self._last_revision(conn, request_id, company_id)
            if last is not None:
                snapshot = dict(last["snapshot"])
                if own == "rejected":
                    # Отозванное после отказа помнит отказ: тот же ответ снова не пройдёт.
                    snapshot["rejected"] = True
                await self._add_revision(conn, request_id, company_id, "withdrawn", snapshot)
        return "deleted"

    @staticmethod
    async def _last_revision(conn: asyncpg.Connection, request_id: int, company_id: int) -> dict | None:
        row = await conn.fetchrow(
            """
            SELECT kind, snapshot FROM mydb.procurement_offer_revisions
            WHERE request_id = $1 AND company_id = $2
            ORDER BY id DESC LIMIT 1
            """,
            request_id,
            company_id,
        )
        return _row(row)

    @staticmethod
    async def _add_revision(
        conn: asyncpg.Connection, request_id: int, company_id: int, kind: str, snapshot: dict
    ) -> None:
        await conn.execute(
            """
            INSERT INTO mydb.procurement_offer_revisions (request_id, company_id, kind, snapshot)
            VALUES ($1, $2, $3, $4::jsonb)
            """,
            request_id,
            company_id,
            kind,
            snapshot,  # кодек jsonb сам делает json.dumps
        )

    async def list_offer_revisions(self, request_id: int, company_id: int | None = None) -> list[dict]:
        """Ревизии заявки от старых к новым; с company_id — одной компании."""
        rows = await self.pool.fetch(
            """
            SELECT id, company_id, kind, snapshot, created_at
            FROM mydb.procurement_offer_revisions
            WHERE request_id = $1 AND ($2::integer IS NULL OR company_id = $2)
            ORDER BY id
            """,
            request_id,
            company_id,
        )
        return [dict(r) for r in rows]

    async def fetch_company_products(
        self, company_id: int, product_ids: list[int], conn: asyncpg.Connection | None = None
    ) -> list[dict]:
        """Товары из списка, принадлежащие именно этой компании (чужие в выборку не попадают)."""
        if not product_ids:
            return []
        rows = await (conn or self.pool).fetch(
            """
            SELECT p.id, p.name, p.price, p.is_published, p.deleted_at,
                   pg.deleted_at AS group_deleted_at, pg.category_id
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE pg.company_id = $1 AND p.id = ANY($2::integer[])
            """,
            company_id,
            product_ids,
        )
        return [dict(r) for r in rows]

    async def list_company_categories(self, company_id: int, conn: asyncpg.Connection | None = None) -> list[dict]:
        """Категории живых опубликованных товаров компании и все их предки (для фильтра ленты)."""
        rows = await (conn or self.pool).fetch(
            """
            WITH RECURSIVE own AS (
                SELECT DISTINCT pg.category_id AS id
                FROM mydb.products p
                JOIN mydb.productgroup pg ON pg.id = p.group_id
                WHERE pg.company_id = $1 AND p.is_published AND p.deleted_at IS NULL
                  AND pg.deleted_at IS NULL AND pg.category_id IS NOT NULL
            ),
            up(id, depth) AS (
                SELECT id, 0 FROM own
                UNION
                SELECT c.parent_id, up.depth + 1
                FROM up JOIN mydb.categories c ON c.id = up.id
                WHERE c.parent_id IS NOT NULL AND up.depth < 20
            )
            SELECT c.id, c.name, c.parent_id, (c.id IN (SELECT id FROM own)) AS has_products
            FROM mydb.categories c
            WHERE c.id IN (SELECT id FROM up)
            ORDER BY c.name, c.id
            """,
            company_id,
        )
        return [dict(r) for r in rows]

    async def city_exists(self, city_id: int, conn: asyncpg.Connection | None = None) -> bool:
        value = await (conn or self.pool).fetchval("SELECT 1 FROM mydb.cities WHERE id = $1", city_id)
        return value is not None

    async def count_request_companies(
        self, request_ids: list[int], conn: asyncpg.Connection | None = None
    ) -> dict[int, int]:
        """Скольким компаниям видна каждая заявка; заявки без единой компании в ответ не попадают."""
        if not request_ids:
            return {}
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT r.id AS request_id, COUNT(*)::int AS companies_count
            {_VISIBLE_COMPANIES_SQL}
              AND r.id = ANY($1::bigint[])
            GROUP BY r.id
            """,
            request_ids,
        )
        return {r["request_id"]: r["companies_count"] for r in rows}

    async def list_category_links(self, conn: asyncpg.Connection | None = None) -> list[dict]:
        """Связи «категория на заказ → товарная категория» с живыми id (миграция 216)."""
        rows = await (conn or self.pool).fetch(
            """
            SELECT DISTINCT mydb.live_category_id(source_category_id) AS source_category_id,
                   mydb.live_category_id(target_category_id) AS target_category_id
            FROM mydb.procurement_category_links
            WHERE mydb.live_category_id(source_category_id) IS NOT NULL
              AND mydb.live_category_id(target_category_id) IS NOT NULL
            """
        )
        return [dict(r) for r in rows]

    async def list_category_sellers(self, conn: asyncpg.Connection | None = None) -> list[dict]:
        """Пары категория × компания, продающая в ней: условия те же, что в формуле видимости."""
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT DISTINCT pg.category_id, pg.company_id
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            JOIN mydb.companies c ON c.id = pg.company_id
            JOIN mydb.users u ON u.id = c.user_id
            WHERE p.is_published AND p.deleted_at IS NULL AND pg.deleted_at IS NULL
              AND pg.category_id IS NOT NULL
              AND {_C_READY} AND u.deleted_at IS NULL
              AND {company_sql_filter("c.id")}
            """
        )
        return [dict(r) for r in rows]

    async def list_direction_sellers(self, conn: asyncpg.Connection | None = None) -> list[dict]:
        """Пары категория × компания из тегов направлений (миграция 236), с живыми id и теми же
        условиями на компанию, что в формуле видимости."""
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT DISTINCT mydb.live_category_id(t.category_id) AS category_id, d.company_id
            FROM mydb.company_directions d
            JOIN mydb.company_direction_tags t ON t.direction_id = d.id
            JOIN mydb.companies c ON c.id = d.company_id
            JOIN mydb.users u ON u.id = c.user_id
            WHERE mydb.live_category_id(t.category_id) IS NOT NULL
              AND {_C_READY} AND u.deleted_at IS NULL
              AND {company_sql_filter("c.id")}
            """
        )
        return [dict(r) for r in rows]

    async def list_new_request_recipients(self, request_id: int, conn: asyncpg.Connection | None = None) -> list[dict]:
        """Все компании, которым эта заявка видна по формуле (адресаты рассылки «новая заявка»)."""
        rows = await (conn or self.pool).fetch(
            f"""
            SELECT c.id AS company_id, c.user_id AS owner_user_id, cu.email, c.name AS company_name
            {_VISIBLE_COMPANIES_SQL}
              AND r.id = $1 AND r.status = 'open'
            ORDER BY c.id
            """,
            request_id,
        )
        return [dict(r) for r in rows]

    async def get_request_notification(self, request_id: int, conn: asyncpg.Connection | None = None) -> dict | None:
        """Что нужно рассылке о заявке. Телефонов и названия проекта здесь нет намеренно."""
        row = await (conn or self.pool).fetchrow(
            """
            SELECT r.id, r.project_id, COALESCE(r.budget_kopecks, pp.budget_kopecks) AS budget_kopecks,
                   COALESCE(r.deadline, pp.deadline) AS deadline, ci.name AS city_name,
                   r.text, r.updated_at,
                   CASE WHEN su.deleted_at IS NULL THEN sp.user_id END AS specialist_user_id
            FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            LEFT JOIN mydb.specialists sp ON sp.id = pp.specialist_id
            LEFT JOIN mydb.users su ON su.id = sp.user_id
            LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
            WHERE r.id = $1 AND r.status = 'open' AND pp.deleted_at IS NULL
              AND mydb.live_category_id(r.category_id) IS NOT NULL
            """,
            request_id,
        )
        return _row(row)

    async def list_request_watchers(self, request_id: int, conn: asyncpg.Connection | None = None) -> dict:
        """Кому слать сигнал сокета: владелец проекта, владельцы компаний с предложением любого статуса
        и (`notified_user_ids`) компаний, получивших рассылку о заявке: она в их «новых», и закрытие,
        отмена или правка меняют число в их меню."""
        row = await (conn or self.pool).fetchrow(
            """
            SELECT CASE WHEN su.deleted_at IS NULL THEN sp.user_id END AS specialist_user_id,
                   COALESCE((
                       SELECT array_agg(DISTINCT c.user_id ORDER BY c.user_id)
                       FROM mydb.procurement_offers o
                       JOIN mydb.companies c ON c.id = o.company_id
                       JOIN mydb.users cu ON cu.id = c.user_id AND cu.deleted_at IS NULL
                       WHERE o.request_id = r.id
                   ), '{}') AS company_user_ids,
                   COALESCE((
                       SELECT array_agg(DISTINCT c.user_id ORDER BY c.user_id)
                       FROM mydb.procurement_request_notified n
                       JOIN mydb.companies c ON c.id = n.company_id
                       JOIN mydb.users cu ON cu.id = c.user_id AND cu.deleted_at IS NULL
                       WHERE n.request_id = r.id
                   ), '{}') AS notified_user_ids
            FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            LEFT JOIN mydb.specialists sp ON sp.id = pp.specialist_id
            LEFT JOIN mydb.users su ON su.id = sp.user_id
            WHERE r.id = $1
            """,
            request_id,
        )
        if row is None:
            return {"specialist_user_id": None, "company_user_ids": [], "notified_user_ids": []}
        return {
            "specialist_user_id": row["specialist_user_id"],
            "company_user_ids": list(row["company_user_ids"]),
            "notified_user_ids": list(row["notified_user_ids"]),
        }

    async def get_offer_notification(self, offer_id: int, conn: asyncpg.Connection | None = None) -> dict | None:
        row = await (conn or self.pool).fetchrow(
            f"""
            SELECT o.id AS offer_id, r.id AS request_id, r.project_id, pp.title AS project_title,
                   r.text AS request_text, COALESCE(r.budget_kopecks, pp.budget_kopecks) AS budget_kopecks,
                   COALESCE(r.deadline, pp.deadline) AS deadline, ci.name AS city_name,
                   (o.status = 'accepted' AND {VISIBLE_TO_COMPANY_SQL.format(company="o.company_id")})
                       AS company_can_view_selected,
                   o.company_id, c.name AS company_name, c.user_id AS company_owner_user_id,
                   cu.email AS company_email,
                   sp.user_id AS specialist_user_id, su.email AS specialist_email,
                   su.username AS specialist_username, sp.full_name AS specialist_name
            FROM mydb.procurement_offers o
            JOIN mydb.procurement_requests r ON r.id = o.request_id
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            JOIN mydb.specialists sp ON sp.id = pp.specialist_id
            JOIN mydb.users su ON su.id = sp.user_id
            JOIN mydb.companies c ON c.id = o.company_id
            JOIN mydb.users cu ON cu.id = c.user_id
            LEFT JOIN mydb.cities ci ON ci.id = pp.city_id
            WHERE o.id = $1 AND pp.deleted_at IS NULL
            """,
            offer_id,
        )
        return _row(row)

    # ------------------------------------------------------------------
    # Обсуждение заявки (чат дизайнера и компании)
    # ------------------------------------------------------------------
    async def list_project_threads(
        self, project_id: int, conn: asyncpg.Connection | None = None
    ) -> list[dict]:
        """Сводка веток обсуждения по всем заявкам проекта для дизайнера."""
        try:
            rows = await (conn or self.pool).fetch(
                f"""
                SELECT m.request_id,
                       m.company_id,
                       c.name AS company_name,
                       COALESCE(c.logo_thumbnail, c.logo) AS company_logo_url,
                       COUNT(*)::int AS messages_count,
                       COUNT(*) FILTER (WHERE m.sender_role = 'company' AND m.read_at IS NULL)::int AS unread_count,
                       (ARRAY_AGG({_MESSAGE_PREVIEW_SQL} ORDER BY m.id DESC))[1] AS last_message_text,
                       (ARRAY_AGG(m.sender_role ORDER BY m.id DESC))[1] AS last_sender_role,
                       MAX(m.created_at) AS last_message_at
                FROM mydb.procurement_request_messages m
                JOIN mydb.procurement_requests r ON r.id = m.request_id
                JOIN mydb.companies c ON c.id = m.company_id
                WHERE r.project_id = $1
                GROUP BY m.request_id, m.company_id, c.name, c.logo_thumbnail, c.logo
                ORDER BY MAX(m.created_at) DESC
                """,
                project_id,
            )
            return [dict(r) for r in rows]
        except asyncpg.UndefinedTableError:
            return []

    async def list_thread_messages(
        self,
        request_id: int,
        company_id: int,
        reader_role: str,
        *,
        before_id: int | None = None,
        limit: int = THREAD_PAGE_DEFAULT,
        conn: asyncpg.Connection | None = None,
        mark_read: bool = True,
    ) -> dict:
        """Страница сообщений ветки (заявка × компания), от новых к старым, в ответе — по порядку.

        Без `before_id` — последние `limit` сообщений, и сообщения собеседника отмечаются
        прочитанными: это открытие ветки. С `before_id` — более старые, чем он (листают вверх),
        и отметки нет: всё непрочитанное отметило ещё открытие. `has_more` — есть ли ещё старше;
        `total` — сколько сообщений в ветке всего (счётчик на вкладке не должен показывать
        размер страницы).
        """
        ex = conn or self.pool
        opposite = "company" if reader_role == "designer" else "designer"
        try:
            # Сначала чтение, потом отметка: в ответе сообщения собеседника, которых читатель ещё не
            # видел, приходят с `read_at = null`, и экран может их выделить. Отметка ставится сразу:
            # счётчик меню гаснет вместе с открытием ветки. Лишняя строка сверх `limit` отвечает
            # на «есть ли старше» без второго запроса.
            rows = await ex.fetch(
                """
                SELECT id, request_id, company_id, sender_role, text, quote_text, quote_sender, read_at, created_at,
                       edited_at, files
                FROM mydb.procurement_request_messages
                WHERE request_id = $1 AND company_id = $2 AND ($3::bigint IS NULL OR id < $3)
                ORDER BY id DESC
                LIMIT $4
                """,
                request_id,
                company_id,
                before_id,
                limit + 1,
            )
            counts = await ex.fetchrow(
                """
                SELECT count(*) AS total,
                       count(*) FILTER (WHERE sender_role = $3 AND read_at IS NULL) AS unread_count
                FROM mydb.procurement_request_messages
                WHERE request_id = $1 AND company_id = $2
                """,
                request_id,
                company_id,
                opposite,
            )
            if before_id is None and mark_read:
                await ex.execute(
                    """
                    UPDATE mydb.procurement_request_messages
                    SET read_at = now()
                    WHERE request_id = $1 AND company_id = $2 AND sender_role = $3 AND read_at IS NULL
                    """,
                    request_id,
                    company_id,
                    opposite,
                )
        except asyncpg.UndefinedTableError:
            return {"messages": [], "has_more": False, "total": 0, "unread_count": 0}
        page = [dict(r) for r in rows[:limit]]
        page.reverse()
        return {
            "messages": page,
            "has_more": len(rows) > limit,
            "total": int(counts["total"]),
            "unread_count": int(counts["unread_count"]),
        }

    async def create_thread_message(
        self,
        request_id: int,
        company_id: int,
        sender_role: str,
        text: str,
        quote_text: str | None = None,
        quote_sender: str | None = None,
        files: list[dict] | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> dict:
        """`files` — уже сверенные с бакетом вложения (`verify_uploaded`)."""
        row = await (conn or self.pool).fetchrow(
            """
            INSERT INTO mydb.procurement_request_messages
                (request_id, company_id, sender_role, text, quote_text, quote_sender, files)
            VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb)
            RETURNING id, request_id, company_id, sender_role, text, quote_text, quote_sender, read_at, created_at,
                      edited_at, files
            """,
            request_id,
            company_id,
            sender_role,
            text,
            quote_text,
            quote_sender,
            [{k: f.get(k) for k in _MESSAGE_FILE_KEYS} for f in files or []],
        )
        return dict(row)

    async def thread_participants(
        self, request_id: int, company_id: int, conn: asyncpg.Connection | None = None
    ) -> dict | None:
        """Кто вправе писать в ветку «заявка × компания» и открыта ли она — для «печатает…».

        Дизайнер — владелец проекта; компания — её владелец, и только пока заявка ей видна
        (та же формула, что у ленты). `None` — заявки нет.
        """
        row = await (conn or self.pool).fetchrow(
            f"""
            SELECT sp.user_id AS designer_user_id, c.user_id AS company_user_id,
                   ({VISIBLE_TO_COMPANY_SQL.format(company="c.id")}) AS company_sees,
                   (r.status = 'open' AND r.replaced_at IS NULL AND pp.status = 'active') AS chat_open
            {REQUEST_FROM_SQL}
            JOIN mydb.companies c ON c.id = $2
            WHERE r.id = $1
            """,
            request_id,
            company_id,
        )
        return dict(row) if row else None

    async def request_chat_open(self, request_id: int, conn: asyncpg.Connection | None = None) -> bool:
        """Писать в обсуждение можно, пока заявка открыта, не разделена и проект открыт."""
        value = await (conn or self.pool).fetchval(
            """
            SELECT r.status = 'open' AND r.replaced_at IS NULL AND pp.status = 'active' AND pp.deleted_at IS NULL
            FROM mydb.procurement_requests r
            JOIN mydb.procurement_projects pp ON pp.id = r.project_id
            WHERE r.id = $1
            """,
            request_id,
        )
        return bool(value)

    async def edit_thread_message(
        self,
        message_id: int,
        request_id: int,
        company_id: int,
        sender_role: str,
        text: str,
        conn: asyncpg.Connection | None = None,
    ) -> dict | None:
        """Правка своего сообщения ветки. `None` — сообщения нет, оно чужое или из другой ветки.

        Первая редакция сохраняется один раз (`original_text`), повторная правка её не трогает.
        Тот же текст — не правка: строка возвращается как есть, без отметки «изменено».
        """
        row = await (conn or self.pool).fetchrow(
            """
            UPDATE mydb.procurement_request_messages
            SET original_text = CASE WHEN text <> $5 THEN COALESCE(original_text, text) ELSE original_text END,
                edited_at = CASE WHEN text <> $5 THEN now() ELSE edited_at END,
                text = $5
            WHERE id = $1 AND request_id = $2 AND company_id = $3 AND sender_role = $4
            RETURNING id, request_id, company_id, sender_role, text, quote_text, quote_sender, read_at, created_at,
                      edited_at, files
            """,
            message_id,
            request_id,
            company_id,
            sender_role,
            text,
        )
        return dict(row) if row else None

    async def get_company_owner_user_id(
        self, company_id: int, conn: asyncpg.Connection | None = None
    ) -> int | None:
        return await (conn or self.pool).fetchval(
            "SELECT user_id FROM mydb.companies WHERE id = $1",
            company_id,
        )

