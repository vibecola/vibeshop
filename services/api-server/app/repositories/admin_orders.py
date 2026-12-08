r"""SQL админского раздела «Заказы».

Отличий от кабинетного `OrdersRepository` три, и все три — следствие того, что
разрез другой:

1. **Компании в условии нет.** Лента идёт по всей площадке, компания — такой же
   необязательный фильтр, как статус. Поэтому `mydb.companies` здесь
   присоединён (кабинету это не нужно: он знает, чей заказ).
2. **Телефон ищется всегда.** В кабинете поиск по телефону намеренно не видит
   заказы в статусе `new`: номер новый заказ не показывает до принятия. У
   админа такого барьера нет — ему видно всё, иначе разбирать жалобу «заказ
   ушёл не туда» пришлось бы по номеру, который поиск не находит.
3. **Нагрузочные заказы по умолчанию скрыты.** `is_load_test` (миграция 155)
   ставит k6, и в сводке площадки его прогон читался бы как всплеск продаж.

Все выборки отсекают `deleted_at IS NULL`: удалённый заказ не показывают и не
считают нигде.
"""
import asyncio
import re
from typing import Any

import asyncpg

# Порядок ленты. Ключи совпадают с `AdminOrdersSort`; выражения подставляются в
# запрос, поэтому таблица закрытая — значение приходит уже разобранным в enum,
# а не строкой из запроса.
_SORT_SQL = {
    "updated": "o.updated_at DESC, o.id DESC",
    "created": "o.created_at DESC, o.id DESC",
    "oldest": "o.created_at ASC, o.id ASC",
    "amount": "o.total_amount DESC NULLS LAST, o.id DESC",
}

# Незавершённые: всё, кроме выполненных и отменённых. Одно определение на
# ленту, сводку и счётчики компаний — разойдясь, они дали бы три разных ответа
# на «сколько сейчас в работе».
_ACTIVE = "o.status NOT IN ('completed', 'cancelled')"

# «Компания не отреагировала»: заказ до сих пор ждёт первого действия, а пришёл
# больше суток назад. Сутки — не порог SLA, а граница «вчерашнее»: заказ,
# пролежавший ночь непринятым, разбирают руками.
_STUCK_HOURS = 24

# Условия плиток «Висят больше суток» и «Перезвон просрочен». Каждое — одна
# строка и на счётчик в сводке, и на отбор ленты, куда плитка ведёт по нажатию:
# разойдясь, они показали бы под числом 5 список из двадцати строк. Время берёт
# сервер базы, а не Python, по той же причине — одна отсечка на оба запроса.
_STUCK = (
    "(o.status IN ('new', 'awaiting_call')"
    f" AND o.created_at < NOW() - make_interval(hours => {_STUCK_HOURS}))"
)
_OVERDUE_CALLBACK = (
    "(o.callback_scheduled_at IS NOT NULL AND o.callback_scheduled_at < NOW()"
    f" AND {_ACTIVE})"
)


class AdminOrdersRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ── отбор ──────────────────────────────────────────────────────

    @staticmethod
    def _where(filters: dict, params: list) -> str:
        """Условие отбора и его параметры.

        Параметры дописываются в `params`, номера считаются от его длины: один
        и тот же отбор идёт и в ленту, и в подсчёт, и дописывать к нему LIMIT
        приходится с разным смещением.
        """
        parts = ["o.deleted_at IS NULL"]

        def add(value: Any) -> str:
            params.append(value)
            return f"${len(params)}"

        if not filters.get("include_test"):
            parts.append("o.is_load_test = FALSE")

        q = (filters.get("q") or "").strip()
        if q:
            pattern = f"%{q}%"
            # Телефон нормализуем так же, как кабинет: +79991234567 и
            # 89991234567 должны находиться одинаково.
            phone_pattern = f"%{re.sub(r'^\+?[78]', '', q)}%"
            # Число — это номер заказа, и номеров у заказа два. «#1024» —
            # сквозной `id`, так его пишет лента. «№7» — номер внутри компании
            # (миграция 181): так заказ называет компания, и с ним приходит
            # жалоба. Голое «7» ищет и то и другое: без фильтра компании это
            # седьмые заказы всех компаний, но компания в строке ленты видна.
            # Длинные цифровые строки номером не считаем: это набранный
            # телефон, и id из него вышел бы за int8.
            digits = q.lstrip("#№").strip()
            number = int(digits) if digits.isdigit() and len(digits) <= 18 else None
            order_id = number if not q.startswith("№") else None
            company_number = number if not q.startswith("#") and number is not None and number <= 2**31 - 1 else None
            parts.append(
                "("
                f"COALESCE(o.customer_name, oa.full_name) ILIKE {add(pattern)}"
                f" OR REGEXP_REPLACE(o.phone, '^\\+?[78]', '') ILIKE {add(phone_pattern)}"
                f" OR c.name ILIKE {add(pattern)}"
                f" OR o.delivery_address ILIKE {add(pattern)}"
                f" OR o.id = {add(order_id)}::bigint"
                f" OR o.company_order_number = {add(company_number)}::int"
                ")"
            )

        if filters.get("status"):
            parts.append(f"o.status = {add(filters['status'])}")
        if filters.get("type"):
            parts.append(f"o.type = {add(filters['type'])}")
        if filters.get("company_id"):
            parts.append(f"o.company_id = {add(filters['company_id'])}")

        active = filters.get("active")
        if active is True:
            parts.append(_ACTIVE)
        elif active is False:
            parts.append("o.status IN ('completed', 'cancelled')")

        has_callback = filters.get("has_callback")
        if has_callback is True:
            parts.append("o.callback_scheduled_at IS NOT NULL")
        elif has_callback is False:
            parts.append("o.callback_scheduled_at IS NULL")

        if filters.get("overdue_callback"):
            parts.append(_OVERDUE_CALLBACK)
        if filters.get("stuck"):
            parts.append(_STUCK)

        if filters.get("date_from"):
            parts.append(f"o.created_at >= {add(filters['date_from'])}")
        if filters.get("date_to"):
            parts.append(f"o.created_at <= {add(filters['date_to'])}")

        return " AND ".join(parts)

    # ── лента ──────────────────────────────────────────────────────

    async def list_orders(
        self,
        *,
        filters: dict,
        sort: str,
        limit: int,
        offset: int,
    ) -> tuple[list[dict], int]:
        params: list[Any] = []
        where = self._where(filters, params)
        order_by = _SORT_SQL.get(sort, _SORT_SQL["updated"])
        params.append(limit)
        limit_param = f"${len(params)}"
        params.append(offset)
        offset_param = f"${len(params)}"

        rows = await self.pool.fetch(
            f"""
            SELECT
                o.id, o.company_order_number, o.customer_id, o.company_id, o.status, o.type,
                COALESCE(o.customer_name, oa.full_name) AS customer_name,
                o.delivery_address,
                ST_AsText(o.delivery_geo::geometry) AS delivery_geo,
                o.delivery_date, o.phone, o.customer_comment, o.manager_comment,
                o.total_amount, o.callback_scheduled_at,
                o.created_at, o.updated_at, o.is_load_test,
                c.name AS company_name,
                COALESCE(c.logo_thumbnail, c.logo) AS company_logo_thumbnail,
                (SELECT COUNT(*)::int FROM orders.order_items oi
                  WHERE oi.order_id = o.id) AS items_count,
                COUNT(*) OVER ()::int AS total_count
            FROM orders.orders o
            LEFT JOIN customer.oauth_accounts oa ON oa.id = o.customer_id
            LEFT JOIN mydb.companies c ON c.id = o.company_id
            WHERE {where}
            ORDER BY {order_by}
            LIMIT {limit_param} OFFSET {offset_param}
            """,
            *params,
        )

        items: list[dict] = []
        for row in rows:
            data = dict(row)
            data.pop("total_count", None)
            name = data.pop("company_name", None)
            logo = data.pop("company_logo_thumbnail", None)
            # `company: null` означает «компанию по этому id не нашли»: заказ
            # ссылается на неё с ON DELETE RESTRICT, так что в норме такого не
            # бывает, но прятать строку из-за этого нельзя — она и есть сигнал.
            data["company"] = (
                {"id": data["company_id"], "name": name, "logo_thumbnail": logo} if name else None
            )
            items.append(data)

        total = int(rows[0]["total_count"]) if rows else 0
        return items, total

    # ── фильтр компаний ────────────────────────────────────────────

    async def list_companies(self, *, q: str | None, include_test: bool, limit: int) -> tuple[list[dict], int]:
        """Компании, у которых есть заказы, свежими первыми.

        Компания без заказов сюда не попадает: в фильтре она дала бы заведомо
        пустую выдачу, а список компаний площадки живёт в своём разделе.
        """
        params: list[Any] = []
        parts = ["o.deleted_at IS NULL"]
        if not include_test:
            parts.append("o.is_load_test = FALSE")
        if q and q.strip():
            params.append(f"%{q.strip()}%")
            parts.append(f"c.name ILIKE ${len(params)}")
        where = " AND ".join(parts)

        params.append(limit)
        limit_param = f"${len(params)}"

        rows, total = await asyncio.gather(
            self.pool.fetch(
                f"""
                SELECT c.id, c.name,
                       COUNT(*)::int AS orders,
                       COUNT(*) FILTER (WHERE {_ACTIVE})::int AS active,
                       MAX(o.created_at) AS last_order_at
                FROM orders.orders o
                JOIN mydb.companies c ON c.id = o.company_id
                WHERE {where}
                GROUP BY c.id, c.name
                ORDER BY MAX(o.created_at) DESC
                LIMIT {limit_param}
                """,
                *params,
            ),
            self.pool.fetchval(
                f"""
                SELECT COUNT(DISTINCT o.company_id)::int
                FROM orders.orders o
                JOIN mydb.companies c ON c.id = o.company_id
                WHERE {where}
                """,
                *params[:-1],
            ),
        )
        return [dict(row) for row in rows], int(total or 0)

    # ── сводка ─────────────────────────────────────────────────────

    async def get_stats(self, *, days: int, include_test: bool) -> dict:
        """Всё, что рисует шапка раздела, одним заходом.

        Запросов пять, и они идут параллельно: каждый отвечает на свой вопрос и
        собрать их в один означало бы читать таблицу заказов под тремя разными
        условиями периода сразу.
        """
        test_clause = "" if include_test else " AND o.is_load_test = FALSE"

        totals_q = f"""
            SELECT
                COUNT(*)::int AS orders,
                COUNT(*) FILTER (WHERE {_ACTIVE})::int AS active,
                COUNT(*) FILTER (WHERE o.status = 'new')::int AS new,
                COUNT(*) FILTER (
                    WHERE o.status IN ('awaiting_call', 'callback_scheduled')
                )::int AS awaiting_call,
                COUNT(*) FILTER (
                    WHERE o.status IN ('preparing', 'ready_for_pickup', 'in_delivery')
                )::int AS in_work,
                COUNT(*) FILTER (WHERE o.status = 'completed')::int AS completed,
                COUNT(*) FILTER (WHERE o.status = 'cancelled')::int AS cancelled,
                COUNT(*) FILTER (WHERE {_STUCK})::int AS stuck,
                COUNT(*) FILTER (WHERE {_OVERDUE_CALLBACK})::int AS overdue_callback,
                COUNT(DISTINCT o.company_id)::int AS companies,
                COUNT(DISTINCT o.customer_id)::int AS customers,
                COALESCE(SUM(o.total_amount) FILTER (WHERE o.status = 'completed'), 0) AS revenue,
                AVG(o.total_amount) FILTER (WHERE o.status = 'completed') AS avg_check,
                COUNT(*) FILTER (WHERE o.status IN ('completed', 'cancelled'))::int AS finished
            FROM orders.orders o
            WHERE o.deleted_at IS NULL{test_clause}
        """

        # Период и предыдущий такой же период одним запросом: два похода за
        # одним и тем же разошлись бы по времени отсечки.
        period_q = f"""
            SELECT
                COUNT(*) FILTER (WHERE o.created_at >= NOW() - make_interval(days => $1))::int AS orders,
                COALESCE(SUM(o.total_amount) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1)
                      AND o.status = 'completed'
                ), 0) AS revenue,
                COUNT(*) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1)
                      AND o.status = 'completed'
                )::int AS completed,
                COUNT(*) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1)
                      AND o.status = 'cancelled'
                )::int AS cancelled,
                COUNT(DISTINCT o.company_id) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1)
                )::int AS companies,
                COUNT(DISTINCT o.customer_id) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1)
                )::int AS customers,
                AVG(o.total_amount) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1)
                      AND o.status = 'completed'
                ) AS avg_check,
                COUNT(*) FILTER (
                    WHERE o.created_at >= NOW() - make_interval(days => $1 * 2)
                      AND o.created_at <  NOW() - make_interval(days => $1)
                )::int AS orders_prev
            FROM orders.orders o
            WHERE o.deleted_at IS NULL{test_clause}
        """

        by_status_q = f"""
            SELECT o.status, COUNT(*)::int AS count
            FROM orders.orders o
            WHERE o.deleted_at IS NULL{test_clause}
            GROUP BY o.status
        """

        by_type_q = f"""
            SELECT o.type, COUNT(*)::int AS count
            FROM orders.orders o
            WHERE o.deleted_at IS NULL{test_clause}
            GROUP BY o.type
        """

        # Ряд дней строится от generate_series, а не от самих заказов: день без
        # заказов обязан быть в ряду нулём, иначе график сожмёт провал и
        # покажет ровную линию там, где заказов не было вовсе.
        daily_q = f"""
            WITH days AS (
                SELECT generate_series(
                    (NOW() AT TIME ZONE 'Europe/Moscow')::date - ($1::int - 1),
                    (NOW() AT TIME ZONE 'Europe/Moscow')::date,
                    INTERVAL '1 day'
                )::date AS day
            ),
            rows AS (
                SELECT (o.created_at AT TIME ZONE 'Europe/Moscow')::date AS day,
                       COUNT(*)::int AS orders,
                       COALESCE(SUM(o.total_amount), 0) AS amount
                FROM orders.orders o
                WHERE o.deleted_at IS NULL{test_clause}
                  AND o.created_at >= NOW() - make_interval(days => $1)
                GROUP BY 1
            )
            SELECT d.day,
                   COALESCE(r.orders, 0)::int AS orders,
                   COALESCE(r.amount, 0) AS amount
            FROM days d
            LEFT JOIN rows r ON r.day = d.day
            ORDER BY d.day
        """

        top_q = f"""
            SELECT c.id, c.name,
                   COUNT(*)::int AS orders,
                   COALESCE(SUM(o.total_amount), 0) AS amount,
                   COUNT(*) FILTER (WHERE {_ACTIVE})::int AS active,
                   COUNT(*) FILTER (WHERE o.status = 'completed')::int AS completed,
                   COUNT(*) FILTER (WHERE o.status = 'cancelled')::int AS cancelled
            FROM orders.orders o
            JOIN mydb.companies c ON c.id = o.company_id
            WHERE o.deleted_at IS NULL{test_clause}
              AND o.created_at >= NOW() - make_interval(days => $1)
            GROUP BY c.id, c.name
            ORDER BY COUNT(*) DESC, c.id
            LIMIT 8
        """

        totals, period, by_status, by_type, daily, top = await asyncio.gather(
            self.pool.fetchrow(totals_q),
            self.pool.fetchrow(period_q, days),
            self.pool.fetch(by_status_q),
            self.pool.fetch(by_type_q),
            self.pool.fetch(daily_q, days),
            self.pool.fetch(top_q, days),
        )

        return {
            "totals": dict(totals) if totals else {},
            "period": dict(period) if period else {},
            "by_status": {row["status"]: row["count"] for row in by_status},
            "by_type": {row["type"]: row["count"] for row in by_type},
            "daily": [dict(row) for row in daily],
            "top_companies": [dict(row) for row in top],
        }
