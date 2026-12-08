"""Окончательное удаление аккаунта кабинета по истечении грейс-периода.

Покрывают ровно то, что было сломано: DELETE строки пользователя падал на
`companies_user_id_fkey ON DELETE RESTRICT`, ошибка гасилась общим `try`, и
аккаунт продолжал пускать владельца внутрь — вместо удаления он бесконечно
показывал «Аккаунт отключён».

- репозиторий: DELETE, а при FK-нарушении — обезличивание в той же транзакции;
- сервис: снятие с витрины, отзыв сессий, изоляция сбоя одного аккаунта;
- вход: отказ после истечения грейса, до зачистки и после неё;
- миграция 171.
"""
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
from fastapi import HTTPException

from app.exceptions import UserPurged
from app.models import UserLogin, UserType
from app.repositories.users import UserRepository
from app.services.account_purge import UNUSABLE_PASSWORD_HASH, AccountPurgeService
from app.services.users import UserService

MIGRATION = (
    Path(__file__).resolve().parent.parent / "migrations" / "178_users_anonymized_at.sql"
)


# --- Фейковый пул: транзакции, DELETE с FK-нарушением по требованию ---------

class _FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeConn:
    def __init__(self, delete_blocked: bool, error=None):
        self.delete_blocked = delete_blocked
        self.error = error or asyncpg.exceptions.ForeignKeyViolationError(
            'update or delete on table "users" violates foreign key constraint'
        )
        self.executed: list[tuple[str, tuple]] = []

    def transaction(self):
        return _FakeTransaction()

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        if self.delete_blocked and "DELETE FROM mydb.users" in sql:
            raise self.error


class _FakeAcquire:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakePool:
    def __init__(self, delete_blocked: bool = False, error=None):
        self.conn = _FakeConn(delete_blocked, error)

    def acquire(self):
        return _FakeAcquire(self.conn)


def _sql_of(conn) -> str:
    return "\n".join(sql for sql, _ in conn.executed)


# --- Репозиторий ------------------------------------------------------------

@pytest.mark.asyncio
async def test_purge_deletes_row_when_nothing_references_it():
    pool = _FakePool(delete_blocked=False)
    outcome = await UserRepository(pool).purge_account(
        user_id=7, company_id=None, specialist_id=3,
        unusable_password_hash=UNUSABLE_PASSWORD_HASH,
    )

    assert outcome == "deleted"
    sql = _sql_of(pool.conn)
    assert "DELETE FROM mydb.users" in sql
    assert "anonymized_at" not in sql


@pytest.mark.asyncio
async def test_purge_anonymizes_when_foreign_key_blocks_delete():
    """Компанию с заказами снести нельзя — аккаунт обезличивается."""
    pool = _FakePool(delete_blocked=True)
    outcome = await UserRepository(pool).purge_account(
        user_id=7, company_id=42, specialist_id=None,
        unusable_password_hash=UNUSABLE_PASSWORD_HASH,
    )

    assert outcome == "anonymized"
    sql = _sql_of(pool.conn)
    assert "DELETE FROM mydb.users" in sql
    assert "anonymized_at = NOW()" in sql
    assert "username      = 'deleted:' || id" in sql
    assert "email         = NULL" in sql
    assert UNUSABLE_PASSWORD_HASH in [
        args[1] for sql_, args in pool.conn.executed if len(args) > 1
    ]


@pytest.mark.asyncio
async def test_purge_anonymizes_when_postgres_18_reports_restrict_violation():
    """PostgreSQL 18 отдаёт `ON DELETE RESTRICT` кодом 23001, а не 23503.

    У asyncpg это `RestrictViolationError` — сосед `ForeignKeyViolationError`,
    а не его наследник. На проде (18.6) зачистка компании из-за этого падала
    целиком: аккаунт с истёкшим грейсом оставался необезличенным.
    """
    pool = _FakePool(
        delete_blocked=True,
        error=asyncpg.exceptions.RestrictViolationError(
            'update or delete on table "users" violates RESTRICT setting of foreign key constraint'
        ),
    )
    outcome = await UserRepository(pool).purge_account(
        user_id=7, company_id=42, specialist_id=None,
        unusable_password_hash=UNUSABLE_PASSWORD_HASH,
    )

    assert outcome == "anonymized"
    assert "anonymized_at = NOW()" in _sql_of(pool.conn)


@pytest.mark.asyncio
async def test_purge_anonymizes_when_the_guard_trigger_refuses():
    """`tr_prevent_hard_delete_user` бракует удаление через RAISE (P0001).

    Это не FK-нарушение, и отдельный класс ошибки asyncpg — ровно та деталь, на
    которой прежний джоб падал вместо того, чтобы удалить аккаунт.
    """
    pool = _FakePool(
        delete_blocked=True,
        error=asyncpg.exceptions.RaiseError("Нельзя удалить пользователя"),
    )
    outcome = await UserRepository(pool).purge_account(
        user_id=7, company_id=42, specialist_id=None,
        unusable_password_hash=UNUSABLE_PASSWORD_HASH,
    )

    assert outcome == "anonymized"
    assert "anonymized_at = NOW()" in _sql_of(pool.conn)


@pytest.mark.asyncio
async def test_purge_unpublishes_profiles_before_touching_the_user():
    """Профиль гасится до удаления пользователя.

    После `specialists.user_id → SET NULL` связь с профилем уже не найти, а
    осиротевший специалист считается живым в сверке Typesense и вернулся бы в
    поиск следующим проходом.
    """
    pool = _FakePool(delete_blocked=False)
    await UserRepository(pool).purge_account(
        user_id=7, company_id=42, specialist_id=3,
        unusable_password_hash=UNUSABLE_PASSWORD_HASH,
    )

    statements = [sql for sql, _ in pool.conn.executed]
    company = next(i for i, s in enumerate(statements) if "mydb.companies" in s)
    specialist = next(i for i, s in enumerate(statements) if "mydb.specialists" in s)
    deletion = next(i for i, s in enumerate(statements) if "DELETE FROM mydb.users" in s)
    assert company < deletion and specialist < deletion
    assert "is_published = FALSE" in statements[company]
    assert "is_published = FALSE" in statements[specialist]


def test_expired_selection_skips_admins_and_already_anonymized():
    """Отбор джоба: только истёкший грейс, только не обезличенные, без админов."""
    text = (
        Path(__file__).resolve().parent.parent / "app" / "repositories" / "users.py"
    ).read_text(encoding="utf-8")
    query = text.split("async def list_expired_deleted")[1].split("    async def")[0]
    assert "u.deleted_at < NOW() - make_interval(days => $1)" in query
    assert "u.anonymized_at IS NULL" in query
    assert "u.user_type <> 'admin'" in query


# --- Сервис -----------------------------------------------------------------

@pytest.fixture(autouse=True)
def content_service():
    """Снятие контента и файлов — своя ответственность, здесь она замокана.

    Проверяется только то, что зачистка её зовёт: сама логика (мягкое удаление
    строк, удаление объектов из S3, манифест возврата) живёт в
    tests/test_account_content.py.
    """
    instance = MagicMock()
    instance.strip = AsyncMock(return_value={"rows": {}, "objects": 0})
    instance.forget = AsyncMock(return_value=0)
    with patch(
        "app.services.account_purge.AccountContentService", return_value=instance
    ):
        yield instance


def _purge_service(rows, outcome="anonymized"):
    pool = MagicMock()
    service = AccountPurgeService(pool, redis=None)
    service.user_repo = MagicMock()
    service.user_repo.list_expired_deleted = AsyncMock(return_value=rows)
    service.user_repo.purge_account = AsyncMock(return_value=outcome)
    service.user_repo.get_deleted_at = AsyncMock(
        return_value=datetime.now(UTC) - timedelta(days=31)
    )
    service.session_repo = MagicMock()
    service.session_repo.revoke_all_for_user = AsyncMock(return_value=[])
    return service


@pytest.mark.asyncio
async def test_purge_expired_removes_company_content_from_search():
    service = _purge_service([{"id": 7, "company_id": 42, "specialist_id": None}])

    with patch("app.services.account_purge.ts_sync") as ts:
        ts.delete_company = AsyncMock()
        ts.delete_all_company_products = AsyncMock()
        ts.delete_all_author_video_posts = AsyncMock()
        stats = await service.purge_expired(grace_days=30)

    assert stats == {"deleted": 0, "anonymized": 1, "failed": 0}
    ts.delete_company.assert_awaited_once_with(42)
    ts.delete_all_company_products.assert_awaited_once()
    ts.delete_all_author_video_posts.assert_awaited_once_with("company", 42)
    service.session_repo.revoke_all_for_user.assert_awaited_once_with(7)


@pytest.mark.asyncio
async def test_purge_strips_files_and_forgets_the_restore_manifest(content_service):
    """Последняя возможность снять файлы — и последняя, где видно, что снимать.

    В момент мягкого удаления S3 мог быть недоступен; тогда фотографии провисели
    бы в публичном бакете весь грейс. Манифест возврата после зачистки не нужен:
    восстановления уже не будет.
    """
    service = _purge_service([{"id": 7, "company_id": 42, "specialist_id": None}])

    with patch("app.services.account_purge.ts_sync") as ts:
        ts.delete_company = AsyncMock()
        ts.delete_all_company_products = AsyncMock()
        ts.delete_all_author_video_posts = AsyncMock()
        await service.purge_expired(grace_days=30)

    content_service.strip.assert_awaited_once()
    assert content_service.strip.await_args.kwargs["company_id"] == 42
    content_service.forget.assert_awaited_once_with(7)


@pytest.mark.asyncio
async def test_purge_removes_company_feeds(importer_feeds):
    """Восстановления уже не будет: фиды сносятся, а не стоят с отметкой вечно —
    в строке фида лежит адрес выгрузки поставщика. Остановка перед удалением
    повторяется для импортёра, который в момент удаления аккаунта был недоступен
    или удалять ещё не умеет."""
    service = _purge_service([{"id": 7, "company_id": 42, "specialist_id": None}])

    with patch("app.services.account_purge.ts_sync") as ts:
        ts.delete_company = AsyncMock()
        ts.delete_all_company_products = AsyncMock()
        ts.delete_all_author_video_posts = AsyncMock()
        await service.purge_expired(grace_days=30)

    assert importer_feeds == [(42, "suspend"), (42, "purge")]


@pytest.mark.asyncio
async def test_purge_of_specialist_touches_no_feeds(importer_feeds):
    service = _purge_service([{"id": 7, "company_id": None, "specialist_id": 5}], outcome="deleted")

    with patch("app.services.account_purge.ts_sync") as ts:
        for name in (
            "delete_specialist", "delete_all_specialist_projects",
            "delete_all_specialist_articles", "delete_all_author_video_posts",
        ):
            setattr(ts, name, AsyncMock())
        await service.purge_expired(grace_days=30)

    assert importer_feeds == []


@pytest.mark.asyncio
async def test_purge_expired_continues_after_a_failed_account():
    """Сбой на одном аккаунте не должен оставлять в живых остальные."""
    service = _purge_service(
        [
            {"id": 1, "company_id": 10, "specialist_id": None},
            {"id": 2, "company_id": None, "specialist_id": 20},
        ]
    )
    service.user_repo.purge_account = AsyncMock(
        side_effect=[RuntimeError("boom"), "deleted"]
    )

    with patch("app.services.account_purge.ts_sync") as ts:
        ts.delete_company = AsyncMock()
        ts.delete_all_company_products = AsyncMock()
        ts.delete_all_author_video_posts = AsyncMock()
        ts.delete_specialist = AsyncMock()
        ts.delete_all_specialist_projects = AsyncMock()
        ts.delete_all_specialist_articles = AsyncMock()
        stats = await service.purge_expired(grace_days=30)

    assert stats == {"deleted": 1, "anonymized": 0, "failed": 1}


@pytest.mark.asyncio
async def test_purge_sweeps_access_tokens_out_of_redis():
    """Access-токен живёт в Redis до часа и о строке в БД не знает."""
    service = _purge_service([{"id": 7, "company_id": None, "specialist_id": None}])
    redis = AsyncMock()
    redis.zmembers = AsyncMock(return_value=["tok-1", "tok-2"])
    redis.delete = AsyncMock()
    service.redis = redis
    service.session_repo.revoke_all_for_user = AsyncMock(return_value=["fam-1"])

    with patch("app.services.account_purge.ts_sync"):
        await service.purge_expired(grace_days=30)

    deleted_keys = [call.args for call in redis.delete.await_args_list]
    assert any("tok-1" in " ".join(args) for args in deleted_keys)


# --- Вход -------------------------------------------------------------------

def _user_row(deleted_at):
    return {
        "id": 7,
        "username": "company",
        "user_type": UserType.COMPANY,
        "password_hash": "$argon2id$v=19$m=32768,t=1,p=2$abc$def",
        "is_active": False,
        "email": "a@b.ru",
        "deleted_at": deleted_at,
        "company_id": 42,
    }


@pytest.mark.asyncio
async def test_login_refused_after_grace_expired():
    """Джоб ходит раз в сутки — вход обязан отказать сам, не дожидаясь его."""
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_username_or_email = AsyncMock(
        return_value=_user_row(datetime.now(UTC) - timedelta(days=31))
    )
    service = UserService(repo)

    with patch("app.utils.security.verify_password_async", new=AsyncMock(return_value=True)):
        with pytest.raises(HTTPException) as exc:
            await service.authenticate_user(
                UserLogin(username="company", password="secret123"),
                ip=None, user_agent=None, session_service=AsyncMock(),
            )

    assert exc.value.status_code == 401
    assert "удал" in exc.value.detail.lower()


@pytest.mark.asyncio
async def test_login_allowed_inside_grace():
    """Внутри грейса вход остаётся: иначе не нажать «восстановить»."""
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_username_or_email = AsyncMock(
        return_value=_user_row(datetime.now(UTC) - timedelta(days=3))
    )
    repo.update_password = AsyncMock()
    service = UserService(repo)
    session_service = AsyncMock()
    session_service.create_session_pair = AsyncMock(return_value=("acc", "ref"))

    with patch("app.utils.security.verify_password_async", new=AsyncMock(return_value=True)), \
         patch("app.services.users.record_user_activity", new=AsyncMock()):
        tokens = await service.authenticate_user(
            UserLogin(username="company", password="secret123"),
            ip=None, user_agent=None, session_service=session_service,
        )

    assert tokens == ("acc", "ref")


@pytest.mark.asyncio
async def test_anonymized_account_cannot_be_restored():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=True)  # anonymized_at IS NOT NULL

    with pytest.raises(UserPurged):
        await UserRepository(pool).restore(7)


# --- Миграция ---------------------------------------------------------------

def test_migration_adds_anonymized_at_and_index():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ALTER TABLE mydb.users" in sql
    assert "ADD COLUMN IF NOT EXISTS anonymized_at" in sql
    assert "idx_users_pending_purge" in sql
