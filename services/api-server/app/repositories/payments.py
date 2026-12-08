import asyncpg


class PaymentsRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def create_payment(
        self,
        *,
        account_id: int,
        amount: int,
        idempotency_key: str,
        provider: str,
        provider_payment_id: str | None = None,
        payment_url: str | None = None,
    ) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # provider возвращается и при повторе: идемпотентный ретрай
                # должен продолжать платёж в том же банке, даже если
                # PAYMENT_DEFAULT_PROVIDER успели переключить.
                existing = await conn.fetchrow(
                    """
                    SELECT id, status, payment_url, provider_payment_id, provider
                    FROM payments.payments
                    WHERE account_id = $1 AND idempotency_key = $2
                    """,
                    account_id, idempotency_key,
                )
                if existing:
                    return dict(existing)

                row = await conn.fetchrow(
                    """
                    INSERT INTO payments.payments
                        (account_id, amount, idempotency_key, status,
                         provider, provider_payment_id, payment_url, purpose)
                    VALUES ($1, $2, $3, 'pending', $4, $5, $6, 'balance_topup')
                    RETURNING id, status, payment_url, provider_payment_id, provider
                    """,
                    account_id, amount, idempotency_key,
                    provider, provider_payment_id, payment_url,
                )
                return dict(row)

    async def begin_register_attempt(
        self, payment_id: int, *, max_attempts: int
    ) -> int | None:
        """Занять номер попытки регистрации заказа (NEC-437, миграция 161).

        Инкремент идёт ДО вызова банка, а не после успешного ответа: смысл
        счётчика в том, что номер израсходован самой отправкой. Если ответ на
        Init потеряется, повтор обязан уйти уже под другим OrderId — иначе банк
        отклонит его как дубль, и платёж застрянет навсегда.

        None означает, что попытку занять не удалось, и причин ровно две:
        строка уже зарегистрирована (гонка двух параллельных повторов —
        UPDATE сериализуется на блокировке строки) либо исчерпан лимит.
        Различает их вызывающий, перечитав строку: здесь этого не сделать
        одним запросом, потому что ветка UNION читала бы снимок, взятый до
        коммита конкурента.
        """
        return await self.pool.fetchval(
            """
            UPDATE payments.payments
            SET register_attempt = register_attempt + 1, updated_at = NOW()
            WHERE id = $1
              AND provider_payment_id IS NULL
              AND register_attempt < $2
            RETURNING register_attempt
            """,
            payment_id, max_attempts,
        )

    async def get_payment(self, payment_id: int) -> dict | None:
        """Строка платежа для повторного разбора после неудачной попытки."""
        row = await self.pool.fetchrow(
            """
            SELECT id, status, payment_url, provider_payment_id, provider,
                   register_attempt
            FROM payments.payments
            WHERE id = $1
            """,
            payment_id,
        )
        return dict(row) if row else None

    async def mark_register_error(self, payment_id: int, error: str) -> None:
        """Записать неудачу регистрации, не трогая статус.

        Статус остаётся pending намеренно: таймаут Init ничего не говорит
        о судьбе заказа — он мог создаться у банка, и именно этот случай
        разбирают руками. Но без записи такая строка неотличима от «клиент
        открыл форму и передумал»: ошибки нет, опросов нет, номера заказа
        как будто тоже. Текст ошибки — то, что видно в карточке админки.
        """
        await self.pool.execute(
            """
            UPDATE payments.payments
            SET error_message = $2, updated_at = NOW()
            WHERE id = $1 AND status = 'pending'
            """,
            payment_id, error,
        )

    async def set_provider_data(
        self, *, payment_id: int, provider_payment_id: str, payment_url: str
    ) -> None:
        await self.pool.execute(
            """
            UPDATE payments.payments
            SET provider_payment_id = $2, payment_url = $3, updated_at = NOW()
            WHERE id = $1
            """,
            payment_id, provider_payment_id, payment_url,
        )

    async def confirm_topup(self, *, payment_id: int) -> dict | None:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                p = await conn.fetchrow(
                    """
                    SELECT id, account_id, amount, status, transaction_id
                    FROM payments.payments
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    payment_id,
                )
                if p is None or p["transaction_id"] is not None or p["status"] != "pending":
                    return None

                # meta не заполняем: связь с платежом держит FK
                # payments.transaction_id (индекс idx_payments_transaction,
                # миграция 133), а номер платежа и так закодирован в
                # idempotency_key. Дублировать его третий раз в JSONB незачем —
                # колонка останется на дефолте '{}'.
                tx = await conn.fetchrow(
                    """
                    INSERT INTO customer.transactions
                        (idempotency_key, account_id, amount, type, status, description)
                    VALUES ($1, $2, $3, 'credit', 'completed', 'Пополнение баланса')
                    RETURNING id
                    """,
                    f"topup:{payment_id}",
                    p["account_id"],
                    p["amount"],
                )

                await conn.execute(
                    """
                    UPDATE customer.oauth_accounts
                    SET balance = balance + $2, updated_at = NOW()
                    WHERE id = $1
                    """,
                    p["account_id"], p["amount"],
                )

                await conn.execute(
                    """
                    UPDATE payments.payments
                    SET status = 'succeeded', transaction_id = $2, updated_at = NOW()
                    WHERE id = $1
                    """,
                    payment_id, tx["id"],
                )
                return {"payment_id": payment_id, "transaction_id": tx["id"],
                        "amount": p["amount"], "account_id": p["account_id"]}

    async def list_pending_for_polling(
        self, *, older_than_seconds: int, limit: int
    ) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, provider_payment_id, provider, amount
            FROM payments.payments
            WHERE status = 'pending'
              AND provider_payment_id IS NOT NULL
              AND (last_polled_at IS NULL
                   OR last_polled_at < NOW() - ($1 || ' seconds')::interval)
            ORDER BY last_polled_at ASC NULLS FIRST
            LIMIT $2
            """,
            str(older_than_seconds), limit,
        )
        return [dict(r) for r in rows]

    async def touch_polled_at(self, payment_id: int) -> None:
        await self.pool.execute(
            "UPDATE payments.payments SET last_polled_at = NOW() WHERE id = $1",
            payment_id,
        )

    async def mark_gateway_error(self, payment_id: int, error: str | None) -> None:
        """Записать ошибку шлюза, не трогая статус.

        Платёж остаётся pending намеренно: ошибка опроса ничего не говорит
        о судьбе денег, и закрывать по ней платёж нельзя. Но error_message
        и updated_at делают такую строку видимой в БД — иначе застрявший
        платёж неотличим от неоплаченного.
        """
        await self.pool.execute(
            """
            UPDATE payments.payments
            SET error_message = $2, last_polled_at = NOW(), updated_at = NOW()
            WHERE id = $1 AND status = 'pending'
            """,
            payment_id, error,
        )

    async def mark_failed(self, payment_id: int, error: str | None = None) -> None:
        await self.pool.execute(
            """
            UPDATE payments.payments
            SET status = 'failed', error_message = $2,
                last_polled_at = NOW(), updated_at = NOW()
            WHERE id = $1 AND status = 'pending'
            """,
            payment_id, error,
        )

    async def mark_expired(self, payment_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE payments.payments
            SET status = 'expired', last_polled_at = NOW(), updated_at = NOW()
            WHERE id = $1 AND status = 'pending'
            """,
            payment_id,
        )

    async def get_settings(self) -> dict | None:
        """Настройки пополнения (синглтон, миграция 134).

        None означает, что строки нет — миграция не применена. Вызывающий
        откатывается на значение из конфига, чтобы пополнения не встали.
        """
        row = await self.pool.fetchrow(
            """
            SELECT topup_min_kopecks, topup_enabled, updated_by, updated_at
            FROM payments.settings
            WHERE singleton = TRUE
            """
        )
        return dict(row) if row else None

    async def update_settings(
        self,
        *,
        topup_min_kopecks: int | None,
        topup_enabled: bool | None,
        updated_by: int | None,
    ) -> dict:
        """Частичное обновление: None-поля оставляют текущее значение.

        COALESCE на стороне UPDATE, а не read-modify-write в сервисе — иначе
        два одновременных PUT (сумма и рубильник) затирали бы правки друг друга.
        Для INSERT-ветки (строки нет) None падает на дефолты таблицы.
        """
        row = await self.pool.fetchrow(
            """
            INSERT INTO payments.settings
                (singleton, topup_min_kopecks, topup_enabled, updated_by, updated_at)
            VALUES (
                TRUE,
                COALESCE($1, 1000),
                COALESCE($2, TRUE),
                $3,
                NOW()
            )
            ON CONFLICT (singleton) DO UPDATE
                SET topup_min_kopecks =
                        COALESCE($1, payments.settings.topup_min_kopecks),
                    topup_enabled =
                        COALESCE($2, payments.settings.topup_enabled),
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
            RETURNING topup_min_kopecks, topup_enabled, updated_by, updated_at
            """,
            topup_min_kopecks, topup_enabled, updated_by,
        )
        return dict(row)

    async def list_payments(
        self,
        *,
        account_id: int,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[dict], int]:
        rows = await self.pool.fetch(
            """
            SELECT id AS payment_id, amount, status, created_at, updated_at,
                   CASE WHEN status = 'pending' THEN payment_url END AS payment_url
            FROM payments.payments
            WHERE account_id = $1
              AND purpose = 'balance_topup'
              AND ($2::text IS NULL OR status = $2)
            ORDER BY created_at DESC, id DESC
            LIMIT $3 OFFSET $4
            """,
            account_id, status, limit, offset,
        )
        total = await self.pool.fetchval(
            """
            SELECT COUNT(*)
            FROM payments.payments
            WHERE account_id = $1
              AND purpose = 'balance_topup'
              AND ($2::text IS NULL OR status = $2)
            """,
            account_id, status,
        )
        return [dict(r) for r in rows], int(total or 0)
