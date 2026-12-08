"""Снапшот Apple: пустой список срезов значит «ждём» только до первого прочитанного.

Снапшот отдаёт историю один раз, а потом Apple убирает его срезы. На проде к
22.10.2026 их не осталось ни одного, и экран месяц писал «Apple ещё собирает
историю» при истории, лежащей в базе с 09.07.
"""
from unittest.mock import AsyncMock

import pytest

from app.clients import appstore_api
from app.services import store_installs
from app.services.store_installs import StoreInstallsService


def _service(monkeypatch, state: dict) -> StoreInstallsService:
    repo = AsyncMock()
    repo.get_state.return_value = state
    monkeypatch.setattr(appstore_api, "list_report_instances", AsyncMock(return_value=[]))
    return StoreInstallsService(repo)


@pytest.mark.asyncio
async def test_прочитанный_снапшот_без_срезов_не_ожидание(monkeypatch):
    service = _service(
        monkeypatch, {"request_id": "req", "report_id": "rep", "last_instance": "2026-09-17"}
    )
    assert await service.sync_apple_history() == 0
    service.repo.save_state.assert_any_await(
        store_installs.SOURCE_APP_STORE_SNAPSHOT, synced=True, error=None
    )


@pytest.mark.asyncio
async def test_снапшот_до_первого_среза_ждёт(monkeypatch):
    service = _service(monkeypatch, {"request_id": "req", "report_id": "rep"})
    await service.sync_apple_history()
    service.repo.save_state.assert_any_await(
        store_installs.SOURCE_APP_STORE_SNAPSHOT,
        error="Apple ещё собирает историю (снапшот готовится несколько суток)",
    )
