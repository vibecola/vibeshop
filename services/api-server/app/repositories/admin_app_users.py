"""SQL экрана «Пользователи» админки: аккаунты приложения, их генерации, начисление.

Аккаунт приложения — строка `customer.oauth_accounts` (свой сиквенс, не
`mydb.users`). Баланс в копейках; сколько это генераций, решает цена из
`ai.photo_generation_pricing`, и она меняется, поэтому в базе хранятся только
копейки, а «генерации» считаются при чтении.

Сутки и часы режутся по Москве, как во всех отчётах api-server.
"""
from __future__ import annotations

import re

import asyncpg

from app.repositories.activity_log import escape_like

_TZ = "Europe/Moscow"

# Что убрать из запроса, чтобы «+7 (916) 123-45-67» читался как цифры.
_PHONE_PUNCT = re.compile(r"[\s+\-()]")

# Префикс ключа ручной правки баланса. Тот же, что у `admin_set_balance`:
# проверка «зачисление без платежа» в разделе «Платежи»
# (`AdminPaymentsRepository.check_credit_without_payment`) пропускает
# транзакции с ним, иначе каждое начисление сотруднику висело бы там проблемой.
ADMIN_ADJUSTMENT_PREFIX = "admin-balance-set:"

_JOB_TITLE_SQL = """
    CONCAT_WS(' · ',
        CASE WHEN j.mode = 'interior' THEN r.name ELSE b.name END,
        s.name)
"""


class AccountGone(Exception):
    """Аккаунт удалён: начислять некому."""


class AdminAppUsersRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    # ─── Список ────────────────────────────────────────────────────────────

    @staticmethod
    def _filters(q: str, provider: str | None) -> tuple[str, list]:
        clauses: list[str] = []
        params: list = []

        if provider:
            params.append(provider)
            clauses.append(f"a.provider = ${len(params)}")

        q = q.strip()
        if q:
            params.append(f"%{escape_like(q)}%")
            like = f"${len(params)}"
            ors = [f"a.email ILIKE {like}", f"a.full_name ILIKE {like}"]
            digits = _PHONE_PUNCT.sub("", q.lstrip("#"))
            if digits.isdigit():
                # Одни цифры: это id или кусок телефона. Телефон сравнивается
                # без форматирования — в базе он записан как пришёл от провайдера.
                if len(digits) <= 18:
                    params.append(int(digits))
                    ors.append(f"a.id = ${len(params)}")
                params.append(f"%{digits}%")
                ors.append(f"regexp_replace(COALESCE(a.phone, ''), '\\D', '', 'g') LIKE ${len(params)}")
            clauses.append("(" + " OR ".join(ors) + ")")

        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    async def list_accounts(
        self, *, q: str, provider: str | None, offset: int, limit: int
    ) -> tuple[list[dict], int]:
        where, params = self._filters(q, provider)
        total = await self.pool.fetchval(
            f"SELECT count(*) FROM customer.oauth_accounts a {where}", *params
        )
        n = len(params)
        rows = await self.pool.fetch(
            f"""
            SELECT a.id, a.provider, a.email, a.full_name, a.phone,
                   a.balance, a.reserved_balance, a.created_at,
                   (a.deleted_at IS NOT NULL) AS deleted,
                   (SELECT count(*) FROM customer.photo_generation_jobs j
                     WHERE j.account_id = a.id) AS generations
            FROM customer.oauth_accounts a
            {where}
            ORDER BY a.id DESC
            OFFSET ${n + 1} LIMIT ${n + 2}
            """,
            *params,
            offset,
            limit,
        )
        return [dict(r) for r in rows], int(total or 0)

    # ─── Карточка ──────────────────────────────────────────────────────────

    async def get_account(self, account_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT a.id, a.provider, a.email, a.full_name, a.phone,
                   a.balance, a.reserved_balance, a.created_at,
                   (a.deleted_at IS NOT NULL) AS deleted,
                   s.last_used_at AS last_seen_at,
                   s.platform     AS last_platform
            FROM customer.oauth_accounts a
            LEFT JOIN LATERAL (
                SELECT last_used_at, platform
                FROM customer.sessions
                WHERE oauth_account_id = a.id
                ORDER BY last_used_at DESC
                LIMIT 1
            ) s ON TRUE
            WHERE a.id = $1
            """,
            account_id,
        )
        return dict(row) if row else None

    async def generation_stats(self, account_id: int) -> dict:
        row = await self.pool.fetchrow(
            f"""
            SELECT count(*)                                         AS total,
                   count(*) FILTER (WHERE status = 'completed')     AS completed,
                   count(*) FILTER (WHERE status = 'failed')        AS failed,
                   count(*) FILTER (WHERE status IN ('pending', 'processing')) AS in_progress,
                   min(created_at)                                  AS first_at,
                   max(created_at)                                  AS last_at,
                   avg(EXTRACT(EPOCH FROM completed_at - COALESCE(started_at, created_at)))
                       FILTER (WHERE status = 'completed' AND completed_at IS NOT NULL)
                                                                    AS avg_duration_seconds,
                   COALESCE(sum(cost_amount) FILTER (WHERE status = 'completed'), 0) AS spent,
                   mode() WITHIN GROUP (
                       ORDER BY EXTRACT(HOUR FROM created_at AT TIME ZONE '{_TZ}')::int
                   )                                                AS peak_hour
            FROM customer.photo_generation_jobs
            WHERE account_id = $1
            """,
            account_id,
        )
        return dict(row)

    async def daily(self, account_id: int, days: int) -> list[dict]:
        rows = await self.pool.fetch(
            f"""
            WITH span AS (
                SELECT generate_series(
                    (now() AT TIME ZONE '{_TZ}')::date - ($2::int - 1),
                    (now() AT TIME ZONE '{_TZ}')::date,
                    interval '1 day'
                )::date AS day
            )
            SELECT span.day,
                   count(j.id) AS total,
                   count(j.id) FILTER (WHERE j.status = 'failed') AS failed
            FROM span
            LEFT JOIN customer.photo_generation_jobs j
              ON j.account_id = $1
             AND (j.created_at AT TIME ZONE '{_TZ}')::date = span.day
            GROUP BY span.day
            ORDER BY span.day
            """,
            account_id,
            days,
        )
        return [dict(r) for r in rows]

    async def recent_jobs(self, account_id: int, limit: int) -> list[dict]:
        rows = await self.pool.fetch(
            f"""
            SELECT j.id, j.mode, j.status, j.error_message, j.cost_amount,
                   j.created_at, j.started_at, j.completed_at,
                   NULLIF({_JOB_TITLE_SQL}, '') AS title,
                   p.thumbnail_url, p.image_url
            FROM customer.photo_generation_jobs j
            LEFT JOIN mydb.rooms r ON r.id = j.room_id
            LEFT JOIN ai.building_types b ON b.id = j.building_type_id
            LEFT JOIN ai.photo_styles s ON s.id = j.style_id
            LEFT JOIN LATERAL (
                SELECT thumbnail_url, image_url
                FROM customer.generated_photos
                WHERE generation_job_id = j.id AND deleted_at IS NULL
                ORDER BY sort_order, id
                LIMIT 1
            ) p ON TRUE
            WHERE j.account_id = $1
            ORDER BY j.created_at DESC, j.id DESC
            LIMIT $2
            """,
            account_id,
            limit,
        )
        return [dict(r) for r in rows]

    async def recent_transactions(self, account_id: int, limit: int) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT t.id, t.type, ABS(t.amount) AS amount, t.status, t.description,
                   t.created_at,
                   t.meta->>'operation' AS operation,
                   t.meta->>'reason'    AS reason,
                   u.username           AS admin_name
            FROM customer.transactions t
            LEFT JOIN mydb.users u
              ON u.id = CASE WHEN (t.meta->>'admin_user_id') ~ '^[0-9]{1,18}$'
                             THEN (t.meta->>'admin_user_id')::bigint END
            WHERE t.account_id = $1
            ORDER BY t.created_at DESC, t.id DESC
            LIMIT $2
            """,
            account_id,
            limit,
        )
        return [dict(r) for r in rows]

    # ─── Начисление ────────────────────────────────────────────────────────

    async def grant(
        self,
        *,
        account_id: int,
        amount: int,
        price: int | None,
        admin_user_id: int | None,
        reason: str,
        request_key: str,
    ) -> dict | None:
        """Прибавляет `amount` копеек к балансу и пишет проводку.

        Прибавка, а не итог: между чтением экрана и нажатием аккаунт мог
        потратить генерацию, и записанный итог молча вернул бы её. Под
        `FOR UPDATE` — так же, как списания.

        `request_key` приходит из формы: повторная отправка той же формы
        (двойной щелчок, повтор после обрыва сети) находит свою проводку и
        второй раз не начисляет. None — аккаунта нет.
        """
        idempotency_key = f"{ADMIN_ADJUSTMENT_PREFIX}{account_id}:grant:{request_key}"
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                account = await conn.fetchrow(
                    """
                    SELECT balance, reserved_balance, deleted_at
                    FROM customer.oauth_accounts
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    account_id,
                )
                if account is None:
                    return None

                existing = await conn.fetchrow(
                    "SELECT id, amount FROM customer.transactions WHERE idempotency_key = $1",
                    idempotency_key,
                )
                if existing is not None:
                    return {
                        "balance": account["balance"],
                        "reserved_balance": account["reserved_balance"],
                        "amount": int(existing["amount"]),
                        "transaction_id": existing["id"],
                        "repeated": True,
                    }

                if account["deleted_at"] is not None:
                    raise AccountGone()

                tx_id = await conn.fetchval(
                    """
                    INSERT INTO customer.transactions
                        (idempotency_key, account_id, amount, type, status, description, meta)
                    VALUES ($1, $2, $3, 'credit', 'completed', $4, $5::jsonb)
                    RETURNING id
                    """,
                    idempotency_key,
                    account_id,
                    amount,
                    "Начисление из админки",
                    # Словарь, не строка: пул кодирует jsonb сам (app/database.py),
                    # и json.dumps дал бы строку внутри jsonb.
                    {
                        "operation": "admin_balance_grant",
                        "admin_user_id": admin_user_id,
                        "previous_balance": account["balance"],
                        "price": price,
                        "reason": reason,
                    },
                )
                balance = await conn.fetchval(
                    """
                    UPDATE customer.oauth_accounts
                    SET balance = balance + $2,
                        version = version + 1,
                        updated_at = NOW()
                    WHERE id = $1
                    RETURNING balance
                    """,
                    account_id,
                    amount,
                )
                return {
                    "balance": balance,
                    "reserved_balance": account["reserved_balance"],
                    "amount": amount,
                    "transaction_id": tx_id,
                    "repeated": False,
                }
