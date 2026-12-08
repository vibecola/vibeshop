"""Удаление аккаунта специалиста затрагивает проекты комплектации (NEC-619)."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.account_content import (
    _REFERENCED_ELSEWHERE_SQL,
    _SPECIALIST_MEDIA_SQL,
    AccountContentRepository,
)


def test_specialist_media_sql_covers_procurement_files():
    for sql in (_SPECIALIST_MEDIA_SQL, _REFERENCED_ELSEWHERE_SQL):
        assert "mydb.procurement_project_files" in sql
    assert "f.url" in _SPECIALIST_MEDIA_SQL and "f.thumbnail_url" in _SPECIALIST_MEDIA_SQL


def _repo():
    conn = MagicMock()
    conn.execute = AsyncMock(return_value="UPDATE 2")
    conn.transaction.return_value.__aenter__ = AsyncMock(return_value=None)
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=None)
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=None)
    pool = MagicMock()
    pool.acquire.return_value = acquire
    return AccountContentRepository(pool), conn


def _sql(conn) -> str:
    return " ".join(" ".join(c.args[0].split()) for c in conn.execute.await_args_list)


@pytest.mark.asyncio
async def test_soft_delete_stamps_projects_and_keeps_requests_open():
    repo, conn = _repo()
    result = await repo.soft_delete_specialist_content(3, "stamp")
    assert "procurement_projects SET deleted_at = $2" in _sql(conn)
    assert "SET status = 'cancelled'" not in _sql(conn)
    assert result["procurement_projects"] == 2


@pytest.mark.asyncio
async def test_restore_clears_only_own_stamp():
    repo, conn = _repo()
    result = await repo.restore_specialist_content(3, "stamp")
    assert "procurement_projects SET deleted_at = NULL" in _sql(conn)
    assert result["procurement_projects"] == 2
