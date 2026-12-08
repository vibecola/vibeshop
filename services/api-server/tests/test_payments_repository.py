from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.payments import PaymentsRepository


def _mock_pool_with_conn(conn):
    pool = MagicMock()
    acquire_cm = MagicMock()
    acquire_cm.__aenter__ = AsyncMock(return_value=conn)
    acquire_cm.__aexit__ = AsyncMock(return_value=False)
    pool.acquire = MagicMock(return_value=acquire_cm)
    return pool


def _conn_with_transaction():
    conn = MagicMock()
    tx_cm = MagicMock()
    tx_cm.__aenter__ = AsyncMock(return_value=None)
    tx_cm.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx_cm)
    return conn


# --- Task 5 ---


@pytest.mark.asyncio
async def test_create_payment_inserts_pending_row():
    conn = _conn_with_transaction()
    conn.fetchrow = AsyncMock(
        side_effect=[
            None,
            {"id": 1, "status": "pending", "payment_url": None,
             "provider": "provider_b"},
        ]
    )
    repo = PaymentsRepository(_mock_pool_with_conn(conn))

    row = await repo.create_payment(
        account_id=42, amount=50000, idempotency_key="abcdef12345",
        provider="provider_b",
    )

    assert row["id"] == 1
    assert row["status"] == "pending"
    assert row["provider"] == "provider_b"
    # provider должен уходить в INSERT явно, а не оставаться на дефолте колонки.
    insert_args = conn.fetchrow.await_args_list[1].args
    assert "provider_b" in insert_args
    conn.fetchrow.assert_awaited()


# --- Task 6 ---


@pytest.mark.asyncio
async def test_confirm_topup_credits_balance_once():
    conn = _conn_with_transaction()
    conn.fetchrow = AsyncMock(side_effect=[
        {"id": 5, "account_id": 42, "amount": 50000,
         "status": "pending", "transaction_id": None},
        {"id": 900},
    ])
    conn.execute = AsyncMock()
    repo = PaymentsRepository(_mock_pool_with_conn(conn))

    result = await repo.confirm_topup(payment_id=5)

    assert result is not None
    insert_call = conn.fetchrow.await_args_list[1]
    assert "INSERT INTO customer.transactions" in insert_call.args[0]
    assert insert_call.args[1] == "topup:5"
    assert conn.execute.await_count == 2


@pytest.mark.asyncio
async def test_confirm_topup_idempotent_when_already_credited():
    conn = _conn_with_transaction()
    conn.fetchrow = AsyncMock(return_value={
        "id": 5, "account_id": 42, "amount": 50000,
        "status": "succeeded", "transaction_id": 900,
    })
    conn.execute = AsyncMock()
    repo = PaymentsRepository(_mock_pool_with_conn(conn))

    result = await repo.confirm_topup(payment_id=5)

    assert result is None
    conn.execute.assert_not_awaited()


# --- Task 7 ---


@pytest.mark.asyncio
async def test_list_pending_for_polling_queries_pending():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{"id": 1, "provider_payment_id": "o1"}])
    repo = PaymentsRepository(pool)

    rows = await repo.list_pending_for_polling(older_than_seconds=15, limit=100)

    assert rows[0]["id"] == 1
    sql = pool.fetch.await_args.args[0]
    assert "status = 'pending'" in sql


@pytest.mark.asyncio
async def test_mark_failed_sets_status():
    pool = MagicMock()
    pool.execute = AsyncMock()
    repo = PaymentsRepository(pool)

    await repo.mark_failed(payment_id=5, error="отказ банка")

    sql = pool.execute.await_args.args[0]
    assert "status = 'failed'" in sql


# --- Task 8 ---


@pytest.mark.asyncio
async def test_list_payments_filters_by_status_and_purpose():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[
        {"id": 1, "amount": 50000, "status": "succeeded",
         "created_at": "t", "updated_at": "t"},
    ])
    pool.fetchval = AsyncMock(return_value=1)
    repo = PaymentsRepository(pool)

    rows, total = await repo.list_payments(
        account_id=42, status="succeeded", limit=20, offset=0,
    )

    assert total == 1
    sql = pool.fetch.await_args.args[0]
    assert "purpose = 'balance_topup'" in sql


# --- NEC-437 ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_begin_register_attempt_increments_and_returns_number():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=2)
    repo = PaymentsRepository(pool)

    attempt = await repo.begin_register_attempt(10, max_attempts=5)

    assert attempt == 2
    sql, *params = pool.fetchval.await_args.args
    assert "register_attempt = register_attempt + 1" in sql
    # Оба условия обязательны: без первого гонка завела бы в банке второй
    # заказ на уже зарегистрированный платёж, без второго повторы плодили бы
    # заказы бесконечно.
    assert "provider_payment_id IS NULL" in sql
    assert "register_attempt < $2" in sql
    assert params == [10, 5]


@pytest.mark.asyncio
async def test_begin_register_attempt_returns_none_when_row_does_not_match():
    """Строка уже зарегистрирована или исчерпала лимит — попытку не занять."""
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=None)

    assert await PaymentsRepository(pool).begin_register_attempt(10, max_attempts=5) is None


@pytest.mark.asyncio
async def test_mark_register_error_keeps_payment_pending():
    """Таймаут Init ничего не говорит о судьбе заказа — закрывать платёж нельзя."""
    pool = MagicMock()
    pool.execute = AsyncMock()

    await PaymentsRepository(pool).mark_register_error(10, "шлюз не ответил")

    sql, *params = pool.execute.await_args.args
    assert "error_message = $2" in sql
    assert "status" not in sql.split("SET")[1].split("WHERE")[0]
    assert "WHERE id = $1 AND status = 'pending'" in sql
    assert params == [10, "шлюз не ответил"]
