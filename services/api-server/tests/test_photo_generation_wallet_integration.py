"""NEC-353: интеграционная проверка кошелька генерации фото на живой БД.

Проверяет полный жизненный цикл средств:
    1. пополнение баланса (top-up),
    2. списание с холдированием (reserve / hold),
    3. фактическое списание при успешной генерации,
    4. возврат холда при ошибке сервиса генерации,
плюс защиту от овердрафта и идемпотентность резерва.

Тест работает с реальной БД (asyncpg) на временном аккаунте, который
удаляется в конце (ON DELETE CASCADE подчищает транзакции/джобы/фото).
Если БД недоступна — модуль пропускается.
"""

import uuid

import asyncpg
import pytest
import pytest_asyncio

from app.config import _SECRET_FILES, _SECRETS_DIR, settings
from app.database import init_db
from app.models.photo_generation import PhotoGenerationRequestCreate
from app.repositories.photo_generation import (
    InsufficientBalanceError,
    PhotoGenerationRepository,
)

# integration — единственный файл во всём suite, которому нужна живая БД.
# Фикстура и так пропускает себя при недоступной базе, но гейт в CI отбирает
# тесты маркером, а не полагается на скип: пропуск — свойство окружения, а
# состав гейта должен быть свойством теста.
pytestmark = [pytest.mark.asyncio, pytest.mark.integration]


def _real_db_password() -> str:
    """conftest подменяет DB_PASSWORD на тестовую заглушку, поэтому реальный
    пароль для интеграционного теста берём напрямую из файла секретов
    (как это делает сам Settings при локальной разработке)."""
    secret_file = _SECRETS_DIR / _SECRET_FILES["DB_PASSWORD"]
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()
    return settings.DB_PASSWORD


async def _connect_pool() -> asyncpg.Pool:
    return await asyncpg.create_pool(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=settings.DB_USER,
        password=_real_db_password(),
        database=settings.DB_NAME,
        min_size=1,
        max_size=3,
        init=init_db,
    )


@pytest_asyncio.fixture
async def wallet_env():
    try:
        pool = await _connect_pool()
    except Exception as exc:  # pragma: no cover - окружение без БД
        pytest.skip(f"DB unavailable: {exc}")

    account_id = await pool.fetchval(
        """
        INSERT INTO customer.oauth_accounts
            (provider, provider_user_id, balance, reserved_balance)
        VALUES ('test', $1, 0, 0)
        RETURNING id
        """,
        f"nec353-{uuid.uuid4()}",
    )
    repo = PhotoGenerationRepository(pool)
    try:
        yield pool, repo, account_id
    finally:
        # Триггер запрещает удалять аккаунт с ненулевым балансом — обнуляем.
        await pool.execute(
            """
            UPDATE customer.oauth_accounts
            SET balance = 0, reserved_balance = 0
            WHERE id = $1
            """,
            account_id,
        )
        await pool.execute(
            "DELETE FROM customer.oauth_accounts WHERE id = $1",
            account_id,
        )
        await pool.close()


async def _balances(pool: asyncpg.Pool, account_id: int) -> tuple[int, int]:
    row = await pool.fetchrow(
        "SELECT balance, reserved_balance FROM customer.oauth_accounts WHERE id = $1",
        account_id,
    )
    return row["balance"], row["reserved_balance"]


async def _topup(repo: PhotoGenerationRepository, account_id: int, amount: int) -> None:
    await repo.set_balance(
        account_id=account_id,
        target_balance=amount,
        admin_user_id=None,
        reason="nec353 top-up",
        idempotency_key=f"topup-{uuid.uuid4()}",
    )


def _interior_request(key: str) -> PhotoGenerationRequestCreate:
    return PhotoGenerationRequestCreate(
        mode="interior",
        room_id=1,
        style_id=1,
        idempotency_key=key,
    )


async def test_topup_credits_balance(wallet_env):
    pool, repo, account_id = wallet_env

    result = await repo.set_balance(
        account_id=account_id,
        target_balance=100,
        admin_user_id=None,
        reason="nec353 top-up",
        idempotency_key=f"topup-{uuid.uuid4()}",
    )

    assert result["delta"] == 100
    assert result["balance"] == 100
    assert result["available_balance"] == 100

    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (100, 0)

    credit = await pool.fetchrow(
        """
        SELECT amount, type, status
        FROM customer.transactions
        WHERE account_id = $1 AND type = 'credit'
        """,
        account_id,
    )
    assert credit["amount"] == 100
    assert credit["status"] == "completed"


async def test_hold_then_debit_on_completion(wallet_env):
    pool, repo, account_id = wallet_env
    await _topup(repo, account_id, 100)

    key = f"job-{uuid.uuid4()}"
    job = await repo.create_generation_job_with_reservation(
        account_id=account_id,
        data=_interior_request(key),
        product_ids=[],
        cost_amount=30,
        placeholder_source_url="https://example.test/p.jpg",
        idempotency_key=key,
    )

    # Деньги захолдированы, но ещё не списаны.
    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (100, 30)

    hold_tx = await pool.fetchrow(
        "SELECT amount, type, status FROM customer.transactions WHERE idempotency_key = $1",
        f"{key}:reserve",
    )
    assert hold_tx["amount"] == -30
    assert hold_tx["type"] == "debit"
    assert hold_tx["status"] == "pending"

    cost = await pool.fetchval(
        "SELECT cost_amount FROM customer.photo_generation_jobs WHERE id = $1",
        job["id"],
    )
    assert cost == 30

    # Завершаем генерацию (как в реальном флоу: pending -> processing -> completed).
    await repo.mark_job_processing(account_id=account_id, job_id=job["id"])
    await repo.complete_job_with_photo(
        account_id=account_id,
        job_id=job["id"],
        image_url="/photo-generation/results/generated.jpg",
        thumbnail_url="/photo-generation/results/generated_thumb.webp",
        source_url="https://example.test/p.jpg",
    )

    # Холд снят, средства списаны фактически.
    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (70, 0)

    hold_status = await pool.fetchval(
        "SELECT status FROM customer.transactions WHERE idempotency_key = $1",
        f"{key}:reserve",
    )
    assert hold_status == "completed"

    job_status = await pool.fetchval(
        "SELECT status FROM customer.photo_generation_jobs WHERE id = $1",
        job["id"],
    )
    assert job_status == "completed"

    photo_count = await pool.fetchval(
        "SELECT COUNT(*) FROM customer.generated_photos WHERE generation_job_id = $1",
        job["id"],
    )
    assert photo_count == 1


async def test_failed_generation_releases_hold(wallet_env):
    pool, repo, account_id = wallet_env
    await _topup(repo, account_id, 100)

    key = f"job-{uuid.uuid4()}"
    job = await repo.create_generation_job_with_reservation(
        account_id=account_id,
        data=_interior_request(key),
        product_ids=[],
        cost_amount=40,
        placeholder_source_url="https://example.test/p.jpg",
        idempotency_key=key,
    )

    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (100, 40)

    # Сервис генерации упал -> возвращаем холд.
    await repo.mark_job_processing(account_id=account_id, job_id=job["id"])
    await repo.fail_job_and_release(
        account_id=account_id,
        job_id=job["id"],
        error_message="AI provider error",
    )

    # Баланс не тронут, резерв возвращён.
    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (100, 0)

    hold_status = await pool.fetchval(
        "SELECT status FROM customer.transactions WHERE idempotency_key = $1",
        f"{key}:reserve",
    )
    assert hold_status == "reversed"

    job_row = await pool.fetchrow(
        "SELECT status, error_message FROM customer.photo_generation_jobs WHERE id = $1",
        job["id"],
    )
    assert job_row["status"] == "failed"
    assert job_row["error_message"] == "AI provider error"


async def test_insufficient_balance_is_rejected(wallet_env):
    pool, repo, account_id = wallet_env
    await _topup(repo, account_id, 10)

    key = f"job-{uuid.uuid4()}"
    with pytest.raises(InsufficientBalanceError):
        await repo.create_generation_job_with_reservation(
            account_id=account_id,
            data=_interior_request(key),
            product_ids=[],
            cost_amount=50,
            placeholder_source_url="https://example.test/p.jpg",
            idempotency_key=key,
        )

    # Ничего не захолдировано и не списано.
    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (10, 0)

    job_exists = await pool.fetchval(
        "SELECT 1 FROM customer.photo_generation_jobs WHERE idempotency_key = $1",
        key,
    )
    assert job_exists is None


async def test_reservation_is_idempotent(wallet_env):
    pool, repo, account_id = wallet_env
    await _topup(repo, account_id, 100)

    key = f"job-{uuid.uuid4()}"
    first = await repo.create_generation_job_with_reservation(
        account_id=account_id,
        data=_interior_request(key),
        product_ids=[],
        cost_amount=30,
        placeholder_source_url="https://example.test/p.jpg",
        idempotency_key=key,
    )
    second = await repo.create_generation_job_with_reservation(
        account_id=account_id,
        data=_interior_request(key),
        product_ids=[],
        cost_amount=30,
        placeholder_source_url="https://example.test/p.jpg",
        idempotency_key=key,
    )

    assert first["id"] == second["id"]

    # Повторный запрос не захолдировал второй раз.
    balance, reserved = await _balances(pool, account_id)
    assert (balance, reserved) == (100, 30)

    hold_count = await pool.fetchval(
        "SELECT COUNT(*) FROM customer.transactions WHERE idempotency_key = $1",
        f"{key}:reserve",
    )
    assert hold_count == 1
