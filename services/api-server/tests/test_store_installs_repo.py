"""Запись суток установок: какие поля трогает каждый отчёт.

У iOS установки и удаления приезжают из двух разных отчётов Apple в одну строку
суток. Запись одного не должна обнулять числа другого, а снапшот истории — ещё
и перебивать свежие сутки ежедневной подписки.
"""

from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.store_installs import StoreInstallsRepository


async def _sql(days: list[dict], *, overwrite: bool) -> tuple[str, list]:
    pool = MagicMock()
    pool.executemany = AsyncMock()
    await StoreInstallsRepository(pool).upsert_days("ios", days, overwrite=overwrite)
    sql, args = pool.executemany.await_args.args
    return " ".join(sql.split()), args


@pytest.mark.asyncio
async def test_удаления_не_трогают_установки():
    sql, args = await _sql(
        [{"day": date(2026, 9, 20), "deletions": 1, "source_ref": "asc:2026-09-21"}],
        overwrite=True,
    )
    assert "installs =" not in sql
    assert "first_downloads" not in sql
    assert "deletions = EXCLUDED.deletions" in sql
    # Отметка файла остаётся за отчётом установок; в новую строку она пишется.
    assert "source_ref = EXCLUDED" not in sql
    assert args ==[("ios", date(2026, 9, 20), 1, "asc:2026-09-21")]


@pytest.mark.asyncio
async def test_загрузки_не_трогают_удаления():
    sql, _ = await _sql(
        [{"day": date(2026, 9, 21), "installs": 4, "first_downloads": 3}],
        overwrite=True,
    )
    assert "installs = EXCLUDED.installs" in sql
    assert "first_downloads = EXCLUDED.first_downloads" in sql
    assert "deletions" not in sql
    assert "source_ref = EXCLUDED.source_ref" in sql


@pytest.mark.asyncio
async def test_снапшот_заполняет_только_пустое():
    sql, _ = await _sql(
        [{"day": date(2026, 9, 16), "installs": 3, "first_downloads": 3}],
        overwrite=False,
    )
    assert "installs = COALESCE(mydb.app_store_installs.installs, EXCLUDED.installs)" in sql
    assert "source_ref = EXCLUDED" not in sql
