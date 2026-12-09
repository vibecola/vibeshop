import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from catalog_importer.workers.api_gate import ApiServerGate


def _gate(health) -> ApiServerGate:
    return ApiServerGate(
        SimpleNamespace(health=health), poll_s=0.01, max_poll_s=0.02
    )


@pytest.mark.asyncio
async def test_gate_starts_open() -> None:
    gate = _gate(AsyncMock(return_value=True))
    assert gate.is_open is True
    await gate.wait()


@pytest.mark.asyncio
async def test_trip_closes_until_api_server_answers() -> None:
    # Пока api-server молчит, воркер не должен брать новых сообщений: каждое
    # взятое и неподтверждённое остаётся в pending и держит очередь.
    answers = [False, False, True]
    health = AsyncMock(side_effect=lambda: answers.pop(0))
    gate = _gate(health)

    gate.trip("выкат")
    assert gate.is_open is False

    await asyncio.wait_for(gate.wait(), timeout=2.0)
    assert gate.is_open is True
    await gate.aclose()


@pytest.mark.asyncio
async def test_second_trip_does_not_start_a_second_prober() -> None:
    gate = _gate(AsyncMock(return_value=False))
    gate.trip("раз")
    first = gate._prober
    gate.trip("два")
    assert gate._prober is first
    await gate.aclose()


@pytest.mark.asyncio
async def test_ensure_ready_trips_when_api_server_is_not_up_yet() -> None:
    # Контейнер поднимается вместе с api-server и успевает прочитать очередь
    # раньше, чем тот начнёт отвечать.
    gate = _gate(AsyncMock(return_value=False))
    await gate.ensure_ready()
    assert gate.is_open is False
    await gate.aclose()


@pytest.mark.asyncio
async def test_ensure_ready_keeps_gate_open_when_api_server_answers() -> None:
    gate = _gate(AsyncMock(return_value=True))
    await gate.ensure_ready()
    assert gate.is_open is True


@pytest.mark.asyncio
async def test_aclose_releases_waiters() -> None:
    # Остановка не должна оставить цикл воркера висеть на закрытых воротах.
    gate = _gate(AsyncMock(return_value=False))
    gate.trip("выкат")
    await gate.aclose()
    await asyncio.wait_for(gate.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_broken_health_check_is_not_an_answer() -> None:
    gate = _gate(AsyncMock(side_effect=RuntimeError("boom")))
    await gate.ensure_ready()
    assert gate.is_open is False
    await gate.aclose()
