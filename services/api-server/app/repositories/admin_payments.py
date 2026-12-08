"""SQL админского раздела «Платежи».

Лента строится над двумя таблицами: payments.payments (пополнения через
эквайринг) и customer.transactions (внутренние движения по балансу). Их
объединяет UNION ALL в CTE ``ops``; транзакции, на которые ссылается платёж,
из второй ветки исключаются — иначе одно пополнение давало бы две строки.

Проверки раздела «Проблемы» считаются в момент запроса, ничего не хранят и
ничего не помечают: это снимок «как сейчас». Проблема исчезает сама, когда
перестаёт выполняться условие.
"""
from typing import Any

import asyncpg

# Ветки ленты. Статусы транзакций приводятся к словарю платежей, чтобы один
# фильтр в UI работал для обеих таблиц (исходное значение — в raw_status).
_OPS_CTE = """
WITH ops AS (
    SELECT
        'payment'::text          AS kind,
        p.id                     AS id,
        p.account_id             AS account_id,
        'credit'::text           AS direction,
        p.amount                 AS amount,
        p.status                 AS raw_status,
        p.status                 AS status,
        p.created_at             AS created_at,
        p.updated_at             AS updated_at,
        p.provider               AS provider,
        p.provider_payment_id    AS provider_payment_id,
        p.error_message          AS error_message,
        p.transaction_id         AS transaction_id,
        NULL::text               AS description,
        p.purpose                AS purpose,
        p.idempotency_key        AS idempotency_key,
        p.last_polled_at         AS last_polled_at,
        p.register_attempt       AS register_attempt,
        p.meta                   AS meta
    FROM payments.payments p

    UNION ALL

    SELECT
        'transaction'::text,
        t.id,
        t.account_id,
        t.type,
        ABS(t.amount),
        t.status,
        CASE t.status
            WHEN 'completed' THEN 'succeeded'
            WHEN 'reversed'  THEN 'failed'
            ELSE 'pending'
        END,
        t.created_at,
        t.created_at,
        NULL::text,
        NULL::text,
        NULL::text,
        NULL::bigint,
        t.description,
        'internal'::text,
        t.idempotency_key,
        NULL::timestamptz,
        NULL::int,
        t.meta
    FROM customer.transactions t
    WHERE NOT EXISTS (
        SELECT 1 FROM payments.payments p2 WHERE p2.transaction_id = t.id
    )
)
"""

_OPS_JOIN = """
FROM ops
LEFT JOIN customer.oauth_accounts a ON a.id = ops.account_id
"""

_ACCOUNT_COLUMNS = """
    a.id            AS acc_id,
    a.email         AS acc_email,
    a.full_name     AS acc_full_name,
    a.provider      AS acc_provider,
    a.balance       AS acc_balance,
    a.reserved_balance AS acc_reserved,
    a.deleted_at    AS acc_deleted_at
"""

# Сколько строк отдаём в карточку проверки. Проверка может найти тысячи —
# админке нужны первые, остальное считается счётчиком.
PROBLEM_ROWS_LIMIT = 5

# Префикс idempotency_key ручной правки баланса из админки
# (app/services/photo_generation.py: admin_set_balance). Такая транзакция
# намеренно живёт без платежа, и проверками её трогать нельзя.
_ADMIN_ADJUSTMENT_PREFIX = "admin-balance-set:"


class AdminPaymentsRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ------------------------------------------------------------------ лента

    def _build_filters(
        self,
        *,
        search: str | None,
        status: str | None,
        direction: str | None,
        kind: str | None,
        op_id: int | None,
        account_id: int | None,
        errors_only: bool,
        date_from: Any,
        date_to: Any,
    ) -> tuple[str, list]:
        conditions: list[str] = []
        params: list = []

        def add(sql: str, value) -> None:
            params.append(value)
            conditions.append(sql.format(n=len(params)))

        # Точный номер операции. Отдельно от search: тот ищет подстрокой по
        # полудюжине полей, и «7» вытаскивал бы заодно всё, где семёрка просто
        # встретилась — в id заказа у банка, в ключе идемпотентности, в тексте
        # ошибки.
        if op_id is not None:
            add("ops.id = ${n}", op_id)
        if status:
            add("ops.status = ${n}", status)
        if direction:
            add("ops.direction = ${n}", direction)
        if kind:
            add("ops.kind = ${n}", kind)
        if account_id is not None:
            add("ops.account_id = ${n}", account_id)
        if errors_only:
            conditions.append("(ops.error_message IS NOT NULL AND ops.error_message <> '')")
        if date_from is not None:
            add("ops.created_at >= ${n}", date_from)
        if date_to is not None:
            add("ops.created_at <= ${n}", date_to)
        if search:
            # Номер операции ищется точным совпадением, остальное — подстрокой.
            # Иначе запрос «10466» подсветил бы ещё и суммы с этими цифрами.
            params.append(f"%{search}%")
            like = f"${len(params)}"
            params.append(search if search.isdigit() else None)
            exact = f"${len(params)}"
            conditions.append(
                f"""(
                    ops.id::text = {exact}
                    OR ops.account_id::text = {exact}
                    OR a.email ILIKE {like}
                    OR a.full_name ILIKE {like}
                    OR ops.provider_payment_id ILIKE {like}
                    OR ops.error_message ILIKE {like}
                    OR ops.description ILIKE {like}
                    OR ops.idempotency_key ILIKE {like}
                )"""
            )

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        return where, params

    async def list_operations(
        self,
        *,
        search: str | None = None,
        status: str | None = None,
        direction: str | None = None,
        kind: str | None = None,
        op_id: int | None = None,
        account_id: int | None = None,
        errors_only: bool = False,
        date_from=None,
        date_to=None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        where, params = self._build_filters(
            search=search, status=status, direction=direction, kind=kind,
            op_id=op_id, account_id=account_id, errors_only=errors_only,
            date_from=date_from, date_to=date_to,
        )

        # id вторым ключом сортировки: у транзакций updated_at нет, а
        # created_at у пачки, созданной одним запросом, совпадает до
        # микросекунд — без него порядок страниц «плавает».
        rows_sql = f"""
            {_OPS_CTE}
            SELECT ops.*, {_ACCOUNT_COLUMNS}
            {_OPS_JOIN}
            {where}
            ORDER BY ops.created_at DESC, ops.id DESC
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
        """
        count_sql = f"""
            {_OPS_CTE}
            SELECT COUNT(*)
            {_OPS_JOIN}
            {where}
        """

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(rows_sql, *params, limit, offset)
            total = await conn.fetchval(count_sql, *params)

        return [dict(r) for r in rows], int(total or 0)

    async def get_operation(self, *, kind: str, op_id: int) -> dict | None:
        sql = f"""
            {_OPS_CTE}
            SELECT ops.*, {_ACCOUNT_COLUMNS}
            {_OPS_JOIN}
            WHERE ops.kind = $1 AND ops.id = $2
        """
        row = await self.pool.fetchrow(sql, kind, op_id)
        return dict(row) if row else None

    async def get_transaction(self, transaction_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, amount, type, status, description, created_at
            FROM customer.transactions
            WHERE id = $1
            """,
            transaction_id,
        )
        return dict(row) if row else None

    async def get_generation_job(self, transaction_id: int) -> dict | None:
        """Генерация, под которую снимали этот резерв.

        Связь односторонняя: job хранит transaction_id, транзакция о job ничего
        не знает. Поэтому ищем по нему — это единственный способ объяснить,
        почему списание вернулось: причина отказа лежит в job.error_message.
        """
        row = await self.pool.fetchrow(
            """
            SELECT id, status, mode, generation_type, provider, provider_status,
                   provider_request_id, error_message, cost_amount,
                   created_at, started_at, completed_at, provider_polled_at
            FROM customer.photo_generation_jobs
            WHERE transaction_id = $1
            ORDER BY id DESC
            LIMIT 1
            """,
            transaction_id,
        )
        return dict(row) if row else None

    async def get_ledger_total(self, account_id: int) -> int:
        total = await self.pool.fetchval(
            """
            SELECT COALESCE(SUM(amount), 0)
            FROM customer.transactions
            WHERE account_id = $1 AND status = 'completed'
            """,
            account_id,
        )
        return int(total or 0)

    async def sync_balance_with_ledger(self, account_id: int) -> dict | None:
        """Переписывает balance суммой проведённых транзакций.

        Корректирующую транзакцию НЕ создаём намеренно: она сдвинула бы и
        книгу, и равенство никогда бы не сошлось. Здесь чинится именно
        колонка balance — книга считается верной.

        Под FOR UPDATE и с пересчётом суммы внутри той же транзакции: иначе
        параллельное списание успеет пройти между чтением и записью, и мы
        затрём его своим устаревшим итогом.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                account = await conn.fetchrow(
                    """
                    SELECT balance, reserved_balance
                    FROM customer.oauth_accounts
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    account_id,
                )
                if account is None:
                    return None

                ledger = await conn.fetchval(
                    """
                    SELECT COALESCE(SUM(amount), 0)
                    FROM customer.transactions
                    WHERE account_id = $1 AND status = 'completed'
                    """,
                    account_id,
                )
                ledger = int(ledger or 0)
                previous = int(account["balance"])
                reserved = int(account["reserved_balance"])

                result = {
                    "account_id": account_id,
                    "previous_balance": previous,
                    "new_balance": previous,
                    "ledger_total": ledger,
                    "reserved_balance": reserved,
                    "changed": False,
                }
                if ledger == previous:
                    return result

                # Опустить баланс ниже уже зарезервированного нельзя: резерв
                # держит деньги под запущенную генерацию, и такой аккаунт
                # мгновенно окажется в минусе по свободным средствам.
                if ledger < reserved:
                    result["blocked_by_reserve"] = True
                    return result

                await conn.execute(
                    """
                    UPDATE customer.oauth_accounts
                    SET balance = $2, version = version + 1, updated_at = NOW()
                    WHERE id = $1
                    """,
                    account_id, ledger,
                )
                result["new_balance"] = ledger
                result["changed"] = True
                return result

    async def get_payment_for_poll(self, payment_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, account_id, amount, status, provider, provider_payment_id,
                   transaction_id, error_message, register_attempt
            FROM payments.payments
            WHERE id = $1
            """,
            payment_id,
        )
        return dict(row) if row else None

    async def get_register_attempts(self, payment_ids: list[int]) -> dict[int, int]:
        """Число отправленных регистраций по платежам одной пачкой.

        Нужно строкам раздела «Проблемы»: номер заказа выводится из id и номера
        попытки (NEC-437), а сами проверки о попытках не знают — тянуть колонку
        в каждую из дюжины их выборок ради одного поля не стоит.
        """
        if not payment_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT id, register_attempt
            FROM payments.payments
            WHERE id = ANY($1::bigint[])
            """,
            payment_ids,
        )
        return {r["id"]: r["register_attempt"] for r in rows}

    # --------------------------------------------------------------- проблемы

    async def check_balance_mismatch(self) -> tuple[list[dict], int]:
        """balance ≠ Σ(проведённых транзакций).

        Знак дельты важен: баланс выше книги — начислили лишнее, ниже —
        клиент недополучил и придёт в поддержку.
        """
        return await self._check(
            """
            SELECT a.id AS account_id, a.email, a.full_name, a.balance,
                   led.total AS ledger, (a.balance - led.total) AS delta
            FROM customer.oauth_accounts a
            JOIN LATERAL (
                SELECT COALESCE(SUM(t.amount), 0) AS total
                FROM customer.transactions t
                WHERE t.account_id = a.id AND t.status = 'completed'
            ) led ON TRUE
            WHERE a.balance <> led.total
            ORDER BY ABS(a.balance - led.total) DESC
            """
        )

    async def check_negative_balance(self) -> tuple[list[dict], int]:
        return await self._check(
            """
            SELECT id AS account_id, email, full_name, balance, reserved_balance
            FROM customer.oauth_accounts
            WHERE balance < 0 OR reserved_balance > balance
            ORDER BY balance ASC
            """
        )

    async def check_stuck_reserve(self) -> tuple[list[dict], int]:
        """Резерв висит, а генерации, под которую его сняли, нет."""
        return await self._check(
            """
            SELECT a.id AS account_id, a.email, a.full_name,
                   a.balance, a.reserved_balance
            FROM customer.oauth_accounts a
            WHERE a.reserved_balance > 0
              AND NOT EXISTS (
                  SELECT 1 FROM customer.photo_generation_jobs j
                  WHERE j.account_id = a.id
                    AND j.status IN ('pending', 'processing')
              )
            ORDER BY a.reserved_balance DESC
            """
        )

    async def check_hung_payments(self, threshold_hours: int) -> tuple[list[dict], int]:
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount,
                   p.created_at, p.last_polled_at, p.error_message
            FROM payments.payments p
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE p.status = 'pending'
              AND p.created_at < NOW() - ($1 || ' hours')::interval
            ORDER BY p.created_at ASC
            """,
            str(threshold_hours),
        )

    async def check_unanswered_registrations(
        self, threshold_minutes: int
    ) -> tuple[list[dict], int]:
        """Заказ отправляли в банк, а ответа не было (NEC-437).

        register_attempt > 0 означает «Init ушёл», provider_payment_id IS NULL —
        «ответ не вернулся». Заказ при этом мог у банка создаться, и найти его
        можно только по нашему номеру — поэтому строка обязана быть видна сразу,
        а не через сутки в «зависших»: поллер такую строку не берёт (ему нечего
        спрашивать), и сама она из этого состояния не выйдет.

        Порог считаем от updated_at: его двигает занятая попытка регистрации,
        так что платёж, чей Init прямо сейчас в полёте, в проверку не попадёт.
        """
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount,
                   p.created_at, p.register_attempt, p.error_message
            FROM payments.payments p
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE p.status = 'pending'
              AND p.provider_payment_id IS NULL
              AND p.register_attempt > 0
              AND p.updated_at < NOW() - ($1 || ' minutes')::interval
            ORDER BY p.created_at DESC
            """,
            str(threshold_minutes),
        )

    async def check_paid_without_transaction(self) -> tuple[list[dict], int]:
        """Худший случай: клиент заплатил, а баланс не вырос."""
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount, p.created_at
            FROM payments.payments p
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE p.status = 'succeeded' AND p.transaction_id IS NULL
            ORDER BY p.created_at DESC
            """
        )

    async def check_open_transactions(self, threshold_minutes: int) -> tuple[list[dict], int]:
        return await self._check(
            """
            SELECT t.id, t.account_id, a.email, a.full_name, t.amount,
                   t.type, t.description, t.created_at
            FROM customer.transactions t
            LEFT JOIN customer.oauth_accounts a ON a.id = t.account_id
            WHERE t.status = 'pending'
              AND t.created_at < NOW() - ($1 || ' minutes')::interval
            ORDER BY t.created_at ASC
            """,
            str(threshold_minutes),
        )

    async def check_desync(self) -> tuple[list[dict], int]:
        """Платёж оплачен, а связанная транзакция говорит другое."""
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount,
                   t.id AS tx_id, t.status AS tx_status, ABS(t.amount) AS tx_amount
            FROM payments.payments p
            JOIN customer.transactions t ON t.id = p.transaction_id
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE p.status = 'succeeded'
              AND (t.status <> 'completed' OR ABS(t.amount) <> p.amount)
            ORDER BY p.created_at DESC
            """
        )

    async def check_duplicate_topups(self, window_seconds: int) -> tuple[list[dict], int]:
        """Два одинаковых пополнения на аккаунт в пределах окна.

        Обычно это повтор idempotency_key или двойное списание с карты —
        клиент заплатил один раз, а начислено дважды.
        """
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount, p.created_at
            FROM payments.payments p
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE p.status = 'succeeded'
              AND EXISTS (
                  SELECT 1 FROM payments.payments q
                  WHERE q.id <> p.id
                    AND q.account_id = p.account_id
                    AND q.amount = p.amount
                    AND q.status = 'succeeded'
                    AND ABS(EXTRACT(EPOCH FROM (q.created_at - p.created_at))) <= $1
              )
            ORDER BY p.created_at DESC
            """,
            window_seconds,
        )

    async def check_credit_without_payment(self) -> tuple[list[dict], int]:
        """Начисление «из ниоткуда»: credit есть, платежа под ним нет.

        Ручную правку баланса админом сюда не считаем: у неё платежа и не
        должно быть, это законная операция с автором и причиной в meta. Иначе
        проверка загоралась бы на каждом начислении из админки и перестала бы
        значить хоть что-то. Опознаём по ключу идемпотентности: он есть у всех
        таких строк, а meta у ранних записей пустая.
        """
        return await self._check(
            f"""
            SELECT t.id, t.account_id, a.email, a.full_name, t.amount,
                   t.description, t.created_at
            FROM customer.transactions t
            LEFT JOIN customer.oauth_accounts a ON a.id = t.account_id
            WHERE t.type = 'credit'
              AND t.idempotency_key NOT LIKE '{_ADMIN_ADJUSTMENT_PREFIX}%'
              AND NOT EXISTS (
                  SELECT 1 FROM payments.payments p WHERE p.transaction_id = t.id
              )
            ORDER BY t.created_at DESC
            """
        )

    async def check_oversized_topups(self, max_kopecks: int) -> tuple[list[dict], int]:
        """Сумма выше PAYMENT_TOPUP_MAX_KOPECKS — значит проверку обошли."""
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount, p.created_at
            FROM payments.payments p
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE p.amount > $1
            ORDER BY p.amount DESC
            """,
            max_kopecks,
        )

    async def check_orphan_payments(self) -> tuple[list[dict], int]:
        return await self._check(
            """
            SELECT p.id, p.account_id, a.email, a.full_name, p.amount,
                   a.deleted_at, p.created_at
            FROM payments.payments p
            LEFT JOIN customer.oauth_accounts a ON a.id = p.account_id
            WHERE a.id IS NULL OR a.deleted_at IS NOT NULL OR a.anonymized_at IS NOT NULL
            ORDER BY p.created_at DESC
            """
        )

    async def _check(self, sql: str, *params) -> tuple[list[dict], int]:
        """Выполняет проверку: первые строки для карточки + общее число.

        Считаем и режем в одном запросе через оконную функцию: две выборки по
        одному условию разошлись бы между собой на активной базе, и счётчик
        показывал бы не то, что в списке.
        """
        wrapped = f"""
            WITH found AS ({sql})
            SELECT found.*, COUNT(*) OVER () AS total_count
            FROM found
            LIMIT {PROBLEM_ROWS_LIMIT}
        """
        rows = await self.pool.fetch(wrapped, *params)
        if not rows:
            return [], 0
        total = int(rows[0]["total_count"])
        return [
            {k: v for k, v in dict(r).items() if k != "total_count"} for r in rows
        ], total
