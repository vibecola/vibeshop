"""Опрос Google Play: что считается выпуском и что попадает в latest_version.

Без сети и без БД: репозиторий версий подменён, чтение трека подменено функцией
`fetch`, которую сервис принимает параметром. `TestClient` здесь не нужен — это
фоновый цикл, а не ручка, и проверять надо решение, а не HTTP.

Данные трека в тестах — настоящей формы, снятой с живого приложения:
`{"name": "2.6.69", "versionCodes": ["78"], "status": "completed"}`.
"""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.models.app_version import AppVersionSettings, MobilePlatform
from app.services.app_versions import AppVersionService
from app.services.play_versions import (
    PlayVersionService,
    extract_version,
    pick_released,
)


class FakeAppVersionRepository:
    # pool — часть интерфейса настоящего репозитория: сервис отдаёт его журналу
    # действий. MagicMock, а не None: запись в журнал всё равно best-effort, но
    # падать на обращении к атрибуту она не должна.
    pool = MagicMock()

    def __init__(self, rows: dict[str, dict] | None = None):
        self.rows = rows or {}
        self.upserts = 0

    async def get(self, platform: MobilePlatform) -> dict | None:
        return self.rows.get(platform.value)

    async def upsert(
        self,
        settings: AppVersionSettings,
        *,
        updated_by: int | None,
    ) -> dict:
        self.upserts += 1
        row = settings.model_dump()
        row["updated_by"] = updated_by
        row["updated_at"] = None
        self.rows[settings.platform.value] = row
        return row


def android_row(**updates) -> dict:
    row = {
        "platform": "android",
        "latest_version": "2.6.0",
        "release_notes": "Что нового в 2.6.0",
        "warn_below_version": "2.0.0",
        "block_below_version": "1.5.0",
        "updated_by": 10,
        "updated_at": None,
    }
    row.update(updates)
    return row


def release(name="2.6.69", status="completed", codes=("78",)) -> dict:
    return {"name": name, "versionCodes": list(codes), "status": status}


def build(repository, releases):
    async def fetch():
        return releases

    return PlayVersionService(AppVersionService(repository), fetch=fetch)


@pytest.fixture
def repo():
    return FakeAppVersionRepository({"android": android_row()})


@pytest.fixture
def quiet_ntfy(monkeypatch):
    """Пуши перехвачены: тесты не должны никуда стучаться, а список — проверяем."""
    sent = []
    monkeypatch.setattr(
        "app.services.play_versions.ntfy.notify",
        lambda title, message, **kwargs: sent.append(title),
    )
    return sent


# --- разбор названия релиза -------------------------------------------------


@pytest.mark.parametrize(
    "name,expected",
    [
        ("2.6.69", "2.6.69"),
        ("v2.6.69", "2.6.69"),
        # Play подставляет versionName сам, но из Play Console поле правится
        # руками — значит прилетит что угодно вокруг номера.
        ("2.6.69 (78)", "2.6.69"),
        ("2.6.69 — хотфикс", "2.6.69"),
        ("2.7", "2.7.0"),
        ("3", "3.0.0"),
        ("2.06.9", "2.6.9"),
        ("хотфикс", None),
        ("релиз 2.6.69", None),
        ("", None),
        (None, None),
    ],
)
def test_extract_version(name, expected):
    assert extract_version(name) == expected


# --- какой релиз считается выпущенным ---------------------------------------


def test_only_completed_counts():
    """Поэтапный раскат выпуском не считается: большинству Play отдаёт старую
    сборку, а приложение уже звало бы обновляться."""
    for status in ("inProgress", "draft", "halted"):
        assert pick_released([release(status=status)]) is None


def test_completed_is_picked():
    assert pick_released([release()])["name"] == "2.6.69"


def test_highest_version_code_wins():
    """Play держит прежний релиз рядом с новым, пока тот не вытеснит его: брать
    первый попавшийся значило бы иногда откатывать latest_version назад."""
    releases = [release("2.6.60", codes=("70",)), release("2.6.69", codes=("78",))]

    assert pick_released(releases)["name"] == "2.6.69"
    assert pick_released(list(reversed(releases)))["name"] == "2.6.69"


def test_empty_track_is_not_a_release():
    assert pick_released([]) is None


# --- что попадает в latest_version ------------------------------------------


@pytest.mark.asyncio
async def test_newer_version_is_written(repo, quiet_ntfy):
    written = await build(repo, [release("2.6.69")]).sync_once()

    assert written == "2.6.69"
    assert repo.rows["android"]["latest_version"] == "2.6.69"
    assert quiet_ntfy == []


@pytest.mark.asyncio
async def test_release_notes_cleared_on_new_version(repo, quiet_ntfy):
    """Текст прошлого релиза не должен переехать на новую версию."""
    await build(repo, [release("2.6.69")]).sync_once()

    assert repo.rows["android"]["release_notes"] is None


@pytest.mark.asyncio
async def test_same_version_is_not_rewritten(repo, quiet_ntfy):
    """Опрос идёт каждые полчаса — «не выше текущей» это обычное состояние
    между релизами, а не ошибка."""
    written = await build(repo, [release("2.6.0")]).sync_once()

    assert written is None
    assert repo.upserts == 0


@pytest.mark.asyncio
async def test_older_version_does_not_roll_back(repo, quiet_ntfy):
    written = await build(repo, [release("2.5.0")]).sync_once()

    assert written is None
    assert repo.rows["android"]["latest_version"] == "2.6.0"
    assert repo.upserts == 0


@pytest.mark.asyncio
async def test_staged_rollout_is_not_written(repo, quiet_ntfy):
    written = await build(repo, [release("2.6.69", status="inProgress")]).sync_once()

    assert written is None
    assert repo.upserts == 0
    assert quiet_ntfy == []


@pytest.mark.asyncio
async def test_unparsable_name_alerts_and_does_not_write(repo, quiet_ntfy):
    """Релиз раскатан, а latest_version остался старым — это тот отказ, который
    иначе никто не заметит."""
    written = await build(repo, [release("хотфикс")]).sync_once()

    assert written is None
    assert repo.upserts == 0
    assert quiet_ntfy == ["Google Play: не разобран номер версии"]


@pytest.mark.asyncio
async def test_version_below_thresholds_alerts_and_does_not_write(quiet_ntfy):
    """Пороги выставили с запасом на будущий релиз — записать нельзя, чинит
    человек."""
    repository = FakeAppVersionRepository(
        {"android": android_row(latest_version=None, warn_below_version="9.9.9")}
    )

    written = await build(repository, [release("2.6.69")]).sync_once()

    assert written is None
    assert repository.upserts == 0
    assert quiet_ntfy == ["Google Play: версия конфликтует с порогами"]


@pytest.mark.asyncio
async def test_fetch_failure_propagates(repo):
    """Разбираться с недоступным Play — дело цикла: он логирует, шлёт push с
    суточным кулдауном и живёт дальше. Сервис молча глотать отказ не должен."""

    async def fetch():
        raise RuntimeError("Google Play недоступен")

    service = PlayVersionService(AppVersionService(repo), fetch=fetch)

    with pytest.raises(RuntimeError):
        await service.sync_once()

    assert repo.upserts == 0


@pytest.mark.asyncio
async def test_thresholds_conflict_raises_from_service(repo):
    """Страховка: сервис версий сообщает о конфликте порогов именно
    HTTPException, и на это опирается ветка с push."""
    from app.models.app_version import AppVersionSettingsUpdate

    service = AppVersionService(
        FakeAppVersionRepository({"android": android_row(warn_below_version="9.9.9")})
    )

    with pytest.raises(HTTPException):
        await service.update_settings(
            MobilePlatform.android,
            AppVersionSettingsUpdate(latest_version="2.6.69"),
            admin_id=None,
        )
