"""Сбои связи с GPTunnel: причина целиком, длинные повторы, push, сторож.

Поводом были шесть упавших генераций 5–6 ноября 2026: обрыв соединения с
пустым текстом ошибки, ложный «Invalid token» и таймаут подключения. Все три
проходили сами за минуты, а мы сдавались за 12 секунд и узнали о них через дни.
"""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest

import app.clients.gptunnel as client
import app.services.gptunnel_health as health
import app.services.photo_generation as svc
from app.config import settings
from app.repositories.gptunnel_incidents import GptunnelIncidentsRepository
from app.repositories.photo_generation import PhotoGenerationRepository
from app.services.photo_generation import PhotoGenerationService
from app.utils.generation_errors import short_error


def _service() -> tuple[PhotoGenerationService, AsyncMock]:
    repo = AsyncMock(spec=PhotoGenerationRepository)
    return PhotoGenerationService(repo), repo


# --- причина обрыва целиком ---


def test_describe_error_walks_the_cause_chain():
    try:
        try:
            raise OSError(-2, "Name or service not known")
        except OSError as cause:
            raise httpx.ConnectError("") from cause
    except httpx.ConnectError as e:
        text = client.describe_error(e)

    # Пустой текст самого ConnectError не прячет причину под ним.
    assert text.startswith("ConnectError ← OSError")
    assert "Name or service not known" in text


def test_describe_error_does_not_repeat_a_rewrapped_exception():
    class ConnectError(Exception):
        """Двойник httpcore.ConnectError: то же имя и тот же текст, что у httpx."""

    try:
        try:
            raise ConnectError("All connection attempts failed")
        except ConnectError as cause:
            raise httpx.ConnectError("All connection attempts failed") from cause
    except httpx.ConnectError as e:
        assert client.describe_error(e) == "ConnectError: All connection attempts failed"


def _http_client(*, raises=None, response=None):
    http = AsyncMock()
    http.__aenter__.return_value = http
    http.post = AsyncMock(side_effect=raises, return_value=response)
    http.get = AsyncMock(side_effect=raises, return_value=response)
    return http


@pytest.mark.asyncio
async def test_create_keeps_the_cause_of_a_connect_error():
    error = httpx.ConnectError("")
    error.__cause__ = ConnectionResetError(104, "Connection reset by peer")
    with patch.object(client.integrations, "request", AsyncMock(side_effect=error)):
        with pytest.raises(client.GptunnelError) as caught:
            await client.create_media_task(model="m", prompt="p")

    assert "Connection reset by peer" in str(caught.value)
    assert caught.value.transient is True


@pytest.mark.asyncio
async def test_create_waits_long_for_an_answer_but_not_for_a_connection():
    response = httpx.Response(200, json={"id": "task-1"})
    mock_req = AsyncMock(return_value=response)
    with patch.object(client.integrations, "request", mock_req):
        assert await client.create_media_task(model="m", prompt="p") == "task-1"

    timeout = mock_req.await_args.kwargs["timeout"]
    assert timeout.connect == settings.GPTUNNEL_REQUEST_TIMEOUT_SECONDS
    assert timeout.read > settings.GPTUNNEL_CREATE_READ_TIMEOUT_SECONDS
    assert timeout.read > timeout.connect


def test_stuck_threshold_outlasts_the_longest_live_generation():
    # Иначе reaper полезет за результатом параллельно с живым опросом.
    longest = (
        settings.GPTUNNEL_RETRY_BUDGET_SECONDS
        + settings.GPTUNNEL_REQUEST_TIMEOUT_SECONDS
        + settings.GPTUNNEL_CREATE_READ_TIMEOUT_SECONDS
        + settings.GPTUNNEL_POLL_TIMEOUT_SECONDS
    )
    assert settings.PHOTO_GENERATION_STUCK_JOB_SECONDS > longest + 120


@pytest.mark.asyncio
async def test_create_marks_a_rejected_key():
    response = httpx.Response(
        502,
        json={"detail": "Invalid token", "auth": True, "transient": False, "definite": False},
    )
    with patch.object(client.integrations, "request", AsyncMock(return_value=response)):
        with pytest.raises(client.GptunnelError) as caught:
            await client.create_media_task(model="m", prompt="p")

    assert caught.value.auth is True
    assert caught.value.transient is False


@pytest.mark.parametrize(("raw", "short"), [
    ('GPTunnel /media/create вернул 401: {"code":2,"message":"Invalid token, check if authorization header '
     'has a valid value."}', "Нейросеть отклонила ключ доступа"),
    ("GPTunnel /balance вернул 403: forbidden", "Нейросеть отклонила ключ доступа"),
    ('GPTunnel /media/create вернул 400: {"code":3,"message":"too many image inputs, max 8"}',
     "Нейросеть вернула ошибку (HTTP 400)"),
    ("Скачивание изображения GPTunnel вернуло 404", "Нейросеть вернула ошибку (HTTP 404)"),
    ("Сетевая ошибка GPTunnel /media/create: ConnectError ← OSError: [Errno -2] Name or service not known",
     "Сбой сети при обращении к нейросети"),
    ("GPTunnel не ответил вовремя на /media/create: ConnectTimeout", "Нейросеть не ответила вовремя"),
])
def test_short_error_names_key_refusal_and_http_status(raw, short):
    assert short_error(raw) == short


# --- повторы создания задачи ---


@pytest.mark.asyncio
async def test_transient_failures_are_retried_past_the_old_three_attempts():
    service, repo = _service()
    down = svc.GptunnelError("Сетевая ошибка GPTunnel /media/create: ConnectError", transient=True)
    create = AsyncMock(side_effect=[down] * 5 + ["task-6"])
    with patch.object(svc, "create_media_task", new=create), \
         patch.object(svc, "wait_for_media", new=AsyncMock(return_value="https://gpt/r.webp")), \
         patch.object(svc.asyncio, "sleep", new=AsyncMock()) as sleep:
        url = await service._create_and_wait_with_retry(account_id=42, job_id=99, prompt="p", images=[])

    assert url == "https://gpt/r.webp"
    assert create.await_count == 6
    # Пауза растёт, но упирается в потолок: 4, 8, 12, 15, 15.
    assert [call.args[0] for call in sleep.await_args_list] == [4.0, 8.0, 12.0, 15.0, 15.0]
    assert repo.set_job_provider_request_id.await_args.kwargs["provider_request_id"] == "task-6"


@pytest.mark.asyncio
async def test_retries_stop_when_the_budget_is_spent(monkeypatch):
    service, _ = _service()
    monkeypatch.setattr(settings, "GPTUNNEL_RETRY_BUDGET_SECONDS", 0.0)
    down = svc.GptunnelError("down", transient=True)
    create = AsyncMock(side_effect=down)
    with patch.object(svc, "create_media_task", new=create), \
         patch.object(svc.asyncio, "sleep", new=AsyncMock()):
        with pytest.raises(svc.GptunnelError):
            await service._create_and_wait_with_retry(account_id=42, job_id=99, prompt="p", images=[])

    assert create.await_count == 1


@pytest.mark.asyncio
async def test_refusal_on_substance_is_not_retried():
    service, _ = _service()
    create = AsyncMock(side_effect=svc.GptunnelError("too many image inputs"))
    with patch.object(svc, "create_media_task", new=create), \
         patch.object(svc.asyncio, "sleep", new=AsyncMock()):
        with pytest.raises(svc.GptunnelError):
            await service._create_and_wait_with_retry(account_id=42, job_id=99, prompt="p", images=[])

    assert create.await_count == 1


@pytest.mark.asyncio
async def test_rejected_key_is_retried_a_few_times_then_gives_up():
    service, _ = _service()
    create = AsyncMock(side_effect=svc.GptunnelError("вернул 401", auth=True))
    with patch.object(svc, "create_media_task", new=create), \
         patch.object(svc.asyncio, "sleep", new=AsyncMock()):
        with pytest.raises(svc.GptunnelError):
            await service._create_and_wait_with_retry(account_id=42, job_id=99, prompt="p", images=[])

    assert create.await_count == svc._AUTH_ATTEMPTS


@pytest.mark.asyncio
async def test_false_key_refusal_passes_on_the_next_attempt():
    service, _ = _service()
    create = AsyncMock(side_effect=[svc.GptunnelError("вернул 401", auth=True), "task-2"])
    with patch.object(svc, "create_media_task", new=create), \
         patch.object(svc, "wait_for_media", new=AsyncMock(return_value="https://gpt/r.webp")), \
         patch.object(svc.asyncio, "sleep", new=AsyncMock()):
        url = await service._create_and_wait_with_retry(account_id=42, job_id=99, prompt="p", images=[])

    assert url == "https://gpt/r.webp"


# --- push о сбое генерации ---


@pytest.fixture
def alerts(monkeypatch):
    monkeypatch.setattr(svc, "_failure_alerted_at", {})
    with patch.object(svc.ntfy, "notify") as notify:
        yield notify


@pytest.mark.asyncio
async def test_failed_job_sends_one_push_per_reason(alerts):
    service, repo = _service()
    repo.fail_job_and_release = AsyncMock(return_value=True)
    raw = 'GPTunnel /media/create вернул 401: {"code":2,"message":"Invalid token"}'

    await service._fail_job(account_id=922, job_id=52, error_message=raw)
    await service._fail_job(account_id=922, job_id=53, error_message=raw)
    await service._fail_job(account_id=926, job_id=56, error_message="GPTunnel не ответил вовремя на /media/create")

    assert repo.fail_job_and_release.await_count == 3
    # Два отказа по ключу — одна новость; таймаут — другая причина, свой push.
    assert alerts.call_count == 2
    title, message = alerts.call_args_list[0].args
    assert title == "ИИ-генерация: сбой"
    assert "Нейросеть отклонила ключ доступа" in message
    assert "Заявка 52, аккаунт 922" in message
    assert "Invalid token" in message


@pytest.mark.asyncio
async def test_no_push_when_the_job_was_already_settled(alerts):
    service, repo = _service()
    repo.fail_job_and_release = AsyncMock(return_value=False)

    await service._fail_job(account_id=42, job_id=99, error_message="down")

    alerts.assert_not_called()


# --- сторож связи ---


def _incident(**over) -> dict:
    started = datetime(2026, 11, 5, 19, 24, tzinfo=UTC)
    base = {
        "id": 7, "started_at": started, "last_failed_at": started, "ended_at": None,
        "failed_checks": 1, "reason": "Сбой сети при обращении к нейросети",
        "error": "Сетевая ошибка GPTunnel /balance: ConnectError", "alerted": False,
    }
    base.update(over)
    return base


@pytest.fixture
def watch(monkeypatch):
    monkeypatch.setattr(health, "_last_check", {})
    repo = AsyncMock(spec=GptunnelIncidentsRepository)
    repo.close_open.return_value = None
    repo.list_recent.return_value = []
    with patch.object(health.ntfy, "notify") as notify:
        yield repo, notify


@pytest.mark.asyncio
async def test_healthy_check_writes_nothing(watch):
    repo, notify = watch
    with patch.object(health.gptunnel, "get_balance", new=AsyncMock(return_value={"balance": 10})):
        assert await health.check_once(repo) is True

    repo.record_failure.assert_not_awaited()
    notify.assert_not_called()
    assert (await health.snapshot(repo))["status"] == "ok"


@pytest.mark.asyncio
async def test_unconfigured_key_in_integrations_does_not_open_false_incident(watch):
    repo, notify = watch
    unconf = health.gptunnel.GptunnelError("GPTUNNEL_API_KEY не задан", not_configured=True)
    with patch.object(health.gptunnel, "get_balance", new=AsyncMock(side_effect=unconf)):
        assert await health.check_once(repo) is True

    repo.record_failure.assert_not_awaited()
    notify.assert_not_called()


@pytest.mark.asyncio
async def test_first_failed_check_is_journaled_without_a_push(watch):
    repo, notify = watch
    repo.record_failure.return_value = _incident(failed_checks=1)
    down = health.gptunnel.GptunnelError("Сетевая ошибка GPTunnel /balance: ConnectError")
    with patch.object(health.gptunnel, "get_balance", new=AsyncMock(side_effect=down)):
        assert await health.check_once(repo) is False

    assert repo.record_failure.await_args.kwargs == {
        "reason": "Сбой сети при обращении к нейросети",
        "error": "Сетевая ошибка GPTunnel /balance: ConnectError",
    }
    notify.assert_not_called()
    repo.mark_alerted.assert_not_awaited()
    state = await health.snapshot(repo)
    assert state["status"] == "down"
    assert state["error"] == "Сетевая ошибка GPTunnel /balance: ConnectError"


@pytest.mark.asyncio
async def test_second_failed_check_in_a_row_sends_one_push(watch):
    repo, notify = watch
    down = health.gptunnel.GptunnelError("GPTunnel /balance вернул 401: Invalid token", auth=True)
    with patch.object(health.gptunnel, "get_balance", new=AsyncMock(side_effect=down)):
        repo.record_failure.return_value = _incident(failed_checks=2)
        await health.check_once(repo)
        repo.record_failure.return_value = _incident(failed_checks=3, alerted=True)
        await health.check_once(repo)

    repo.mark_alerted.assert_awaited_once_with(7)
    assert notify.call_count == 1
    assert "Нейросеть отклонила ключ доступа" in notify.call_args.args[1]


@pytest.mark.asyncio
async def test_recovery_is_announced_only_after_an_announced_outage(watch):
    repo, notify = watch
    started = datetime(2026, 11, 6, 7, 50, tzinfo=UTC)
    closed = _incident(started_at=started, ended_at=started + timedelta(minutes=5), failed_checks=5)
    with patch.object(health.gptunnel, "get_balance", new=AsyncMock(return_value={})):
        repo.close_open.return_value = {**closed, "alerted": False}
        await health.check_once(repo)
        notify.assert_not_called()

        repo.close_open.return_value = {**closed, "alerted": True}
        await health.check_once(repo)

    assert notify.call_args.args[0] == "GPTunnel снова отвечает"
    assert "5 мин" in notify.call_args.args[1]


@pytest.mark.asyncio
async def test_snapshot_is_unknown_before_the_first_check(watch):
    repo, _ = watch
    repo.list_recent.return_value = [_incident(ended_at=datetime(2026, 11, 5, 19, 27, tzinfo=UTC))]

    state = await health.snapshot(repo)

    assert state["status"] == "unknown"
    assert state["checked_at"] is None
    assert state["incidents"][0]["id"] == 7


@pytest.mark.asyncio
@pytest.mark.parametrize(("definite",), [(True,), (False,)])
async def test_create_propagates_definite_flag(definite):
    response = httpx.Response(
        502,
        json={"detail": "provider error", "definite": definite, "transient": False, "auth": False},
    )
    with patch.object(client.integrations, "request", AsyncMock(return_value=response)):
        with pytest.raises(client.GptunnelError) as caught:
            await client.create_media_task(model="m", prompt="p")

    assert caught.value.definite is definite


@pytest.mark.asyncio
async def test_lost_create_answer_is_not_a_rejection():
    error = httpx.ReadTimeout("slow")
    with patch.object(client.integrations, "request", AsyncMock(side_effect=error)):
        with pytest.raises(client.GptunnelError) as caught:
            await client.create_media_task(model="m", prompt="p")

    assert caught.value.definite is False
    assert caught.value.transient is False
