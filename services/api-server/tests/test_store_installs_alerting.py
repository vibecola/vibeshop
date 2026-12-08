"""Тянучка установок: случайный сбой магазина — WARNING, долгое молчание — ERROR.

ERROR уходит в GlitchTip отдельным событием (`LoggingIntegration`,
`event_level=ERROR`), и раньше туда попадал каждый таймаут Analytics Reports
API у Apple, хотя через час тот же ключ снова работал.
"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.clients import appstore_api
from app.services import store_installs
from app.services.store_installs import StoreInstallsService


def _service(fail: bool) -> StoreInstallsService:
    service = StoreInstallsService(AsyncMock())
    error = appstore_api.AppStoreApiError("App Store Connect API недоступен: ReadTimeout('')")
    for name in (
        "sync_apple",
        "sync_apple_history",
        "sync_apple_deletions",
        "sync_apple_deletions_history",
        "sync_google",
    ):
        failing = fail and name == "sync_apple"
        setattr(service, name, AsyncMock(side_effect=error) if failing else AsyncMock(return_value=0))
    return service


@pytest.fixture
def log(monkeypatch):
    # Логгеры проекта не передают записи наверх (`propagate = False`), так что
    # caplog их не видит — уровень проверяется по вызванному методу.
    logger = MagicMock()
    monkeypatch.setattr(store_installs, "logger", logger)
    return logger


def _levels(log) -> list[str]:
    return [
        call[0]
        for call in log.method_calls
        if call[0] in ("warning", "error") and call.args[1] == store_installs.SOURCE_APP_STORE
    ]


@pytest.mark.asyncio
async def test_сбой_ниже_порога_только_warning(log):
    service = _service(fail=True)
    for _ in range(store_installs.ALERT_AFTER_FAILURES - 1):
        result = await service.sync_once()
    assert result[store_installs.SOURCE_APP_STORE].startswith("ошибка")
    assert _levels(log) == ["warning"] * (store_installs.ALERT_AFTER_FAILURES - 1)


@pytest.mark.asyncio
async def test_отказ_подряд_до_порога_становится_error(log):
    service = _service(fail=True)
    for _ in range(store_installs.ALERT_AFTER_FAILURES):
        await service.sync_once()
    assert _levels(log)[-1] == "error"


@pytest.mark.asyncio
async def test_удачный_заход_сбрасывает_счёт(log):
    service = _service(fail=True)
    for _ in range(store_installs.ALERT_AFTER_FAILURES - 1):
        await service.sync_once()
    service.sync_apple = AsyncMock(return_value=3)
    await service.sync_once()
    service.sync_apple = AsyncMock(side_effect=appstore_api.AppStoreApiError("401"))
    log.reset_mock()
    await service.sync_once()
    assert _levels(log) == ["warning"]


@pytest.mark.asyncio
async def test_ошибка_по_прежнему_пишется_в_состояние():
    service = _service(fail=True)
    await service.sync_once()
    service.repo.save_state.assert_any_await(
        store_installs.SOURCE_APP_STORE, error="App Store Connect API недоступен: ReadTimeout('')"
    )
