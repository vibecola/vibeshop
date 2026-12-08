"""Вебхук App Store Connect: подпись доставки и запись выпущенной версии.

Без сети и без БД: репозиторий версий подменён, поход в App Store Connect API
подменён тоже, сервис собирается на них и подставляется через
dependency_overrides. Проверяется ровно то, что ручка решает сама, — сходится ли
подпись, считается ли событие выпуском, ходим ли мы за номером версии и что
после этого лежит в `latest_version`.

Форма доставки здесь — настоящая, снятая с живого события 2026-09-11: состояние
в `data.attributes.newValue`, ссылка на ресурс в `relationships.instance`, и
номера версии в теле НЕТ. Прежние тесты строили payload с `versionString`
внутри, которого Apple не присылает, и потому были зелёными на коде, который в
проде не сработал бы ни разу.
"""

import base64
import hashlib
import hmac
import json
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.clients.appstore_api import AppStoreApiError, AppStoreApiNotConfigured
from app.config import settings as app_settings
from app.main import app
from app.models.app_version import AppVersionSettings, MobilePlatform
from app.routers.appstore_connect import get_appstore_webhook_service
from app.services.app_versions import AppVersionService
from app.services.appstore_webhook import AppStoreWebhookService, normalize_version
from tests.route_list import flat_routes

SECRET = "appstore-webhook-test-secret"
URL = "/api/appstoreconnect"
VERSION_ID = "5981c24c-ad45-45ce-8bcf-1f815ee4bd10"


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


class BrokenRepository(FakeAppVersionRepository):
    async def get(self, platform: MobilePlatform) -> dict | None:
        raise RuntimeError("БД недоступна")


class FakeAppStoreApi:
    """Подмена похода за номером версии.

    Считает вызовы: половина смысла тестов «не выпуск» в том, что до сети дело
    не доходит вовсе — иначе каждый Ping тратил бы запрос к Apple.
    """

    def __init__(self, version: str = "2.7.0", platform: str = "IOS", error: Exception | None = None):
        self.version = version
        self.platform = platform
        self.error = error
        self.calls: list[str] = []

    async def fetch_version(self, version_id: str) -> dict:
        self.calls.append(version_id)
        if self.error is not None:
            raise self.error
        return {"versionString": self.version, "platform": self.platform}


def ios_row(**updates) -> dict:
    row = {
        "platform": "ios",
        "latest_version": "2.6.0",
        "release_notes": "Что нового в 2.6.0",
        "warn_below_version": "2.0.0",
        "block_below_version": "1.5.0",
        "updated_by": 10,
        "updated_at": None,
    }
    row.update(updates)
    return row


def delivery(
    state: str = "READY_FOR_DISTRIBUTION",
    *,
    version_id: str = VERSION_ID,
    resource: str = "appStoreVersions",
    event_type: str = "appStoreVersionAppVersionStateUpdated",
) -> dict:
    """Доставка в той форме, в какой её действительно присылает Apple."""
    body = {
        "data": {
            "type": event_type,
            "id": "051b506c-65ef-4b2f-864d-d998cc254b1a",
            "version": 1,
            "attributes": {
                "newValue": state,
                "oldValue": "WAITING_FOR_REVIEW",
                "timestamp": "2026-09-11T20:40:28.323Z",
            },
        }
    }
    if version_id:
        body["data"]["relationships"] = {
            "instance": {
                "data": {"type": resource, "id": version_id},
                "links": {
                    "self": "https://api.appstoreconnect.apple.com/v1/appStoreVersions/"
                    + version_id
                },
            }
        }
    return body


def hex_signature(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def base64_signature(body: bytes, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


@pytest.fixture
def api(monkeypatch) -> FakeAppStoreApi:
    """Подменённый поход за номером версии."""
    fake = FakeAppStoreApi()
    monkeypatch.setattr("app.clients.appstore_api.fetch_version", fake.fetch_version)
    return fake


@pytest.fixture
def repo(monkeypatch):
    """Секрет, подменённый сервис и чистые overrides после теста."""
    monkeypatch.setattr(app_settings, "APPSTORE_WEBHOOK_SECRET", SECRET)
    repository = FakeAppVersionRepository({"ios": ios_row()})
    app.dependency_overrides[get_appstore_webhook_service] = (
        lambda: AppStoreWebhookService(AppVersionService(repository))
    )
    yield repository
    app.dependency_overrides.pop(get_appstore_webhook_service, None)


def post(body: bytes, signature: str | None, header: str = "X-Apple-Signature"):
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers[header] = signature
    return TestClient(app).post(URL, content=body, headers=headers)


def send(payload: dict, secret: str = SECRET):
    body = json.dumps(payload).encode("utf-8")
    return post(body, hex_signature(body, secret))


# --- подпись ---------------------------------------------------------------


def test_hex_signature_accepted_and_version_written(repo, api):
    api.version = "2.7.0"

    response = send(delivery())

    assert response.status_code == 200
    assert response.json() == {"status": "updated", "version": "2.7.0"}
    assert repo.rows["ios"]["latest_version"] == "2.7.0"
    assert api.calls == [VERSION_ID]


def test_base64_signature_accepted(repo, api):
    """Кодировка подписи в документации не названа — принимаются обе."""
    api.version = "2.8.0"
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, base64_signature(body))

    assert response.status_code == 200
    assert repo.rows["ios"]["latest_version"] == "2.8.0"


def test_hmacsha256_prefix_accepted(repo, api):
    """Формат живой доставки: `hmacsha256=<hex>`.

    Ручка снимала только `sha256=`, с которого это написание не начинается, —
    и отвечала 403 на каждое событие, включая Ping от кнопки Test.
    """
    api.version = "2.9.1"
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, f"hmacsha256={hex_signature(body)}")

    assert response.status_code == 200
    assert repo.rows["ios"]["latest_version"] == "2.9.1"


def test_prefixed_wrong_signature_rejected(repo, api):
    """Снятие префикса не должно превращаться в «принимаем что угодно»."""
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, f"hmacsha256={hex_signature(body, 'другой-секрет')}")

    assert response.status_code == 403
    assert repo.upserts == 0
    assert api.calls == []


def test_sha256_prefix_accepted(repo, api):
    api.version = "2.9.0"
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, f"sha256={hex_signature(body)}")

    assert response.status_code == 200
    assert repo.rows["ios"]["latest_version"] == "2.9.0"


def test_uppercase_hex_signature_accepted(repo, api):
    api.version = "3.0.0"
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, hex_signature(body).upper())

    assert response.status_code == 200
    assert repo.rows["ios"]["latest_version"] == "3.0.0"


def test_wrong_signature_rejected(repo, api):
    response = send(delivery(), secret="другой-секрет")

    assert response.status_code == 403
    assert repo.upserts == 0
    assert api.calls == []


def test_missing_signature_header_rejected(repo, api):
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, None)

    assert response.status_code == 403
    assert repo.upserts == 0


def test_alternate_signature_header_accepted(repo, api):
    body = json.dumps(delivery()).encode("utf-8")

    response = post(body, hex_signature(body), header="X-Apple-Webhook-Signature")

    assert response.status_code == 200


def test_empty_secret_rejects_everything(repo, api, monkeypatch):
    """Пустой секрет закрывает ручку, а не открывает: HMAC с пустым ключом
    считается прекрасно, и подпись сошлась бы у кого угодно."""
    monkeypatch.setattr(app_settings, "APPSTORE_WEBHOOK_SECRET", "")

    response = send(delivery(), secret="")

    assert response.status_code == 403
    assert repo.upserts == 0


def test_signature_is_checked_over_raw_bytes(repo, api):
    """Тело с юникодом и нестандартными пробелами: подпись считается по
    исходным байтам, а не по пересобранному JSON."""
    api.version = "2.7.0"
    body = (
        '{"data": {"type":"appStoreVersionAppVersionStateUpdated",\n'
        '  "attributes":  {"newValue": "READY_FOR_SALE", "note": "релиз «Благоустрой»"},'
        ' "relationships": {"instance": {"data": {"type": "appStoreVersions",'
        ' "id": "' + VERSION_ID + '"}}}}}'
    ).encode()

    response = post(body, hex_signature(body))

    assert response.status_code == 200
    assert repo.rows["ios"]["latest_version"] == "2.7.0"


# --- какие события считаются выпуском --------------------------------------


def test_pending_developer_release_is_not_a_release(repo, api):
    """Версия одобрена, но в магазине её ещё нет: обещать обновление, которое
    нельзя скачать, нельзя."""
    response = send(delivery("PENDING_DEVELOPER_RELEASE"))

    assert response.status_code == 200
    assert response.json()["status"] == "not_released"
    assert repo.upserts == 0
    assert api.calls == []


def test_in_review_is_not_a_release(repo, api):
    """Ровно та доставка, что пришла 2026-09-11."""
    response = send(delivery("IN_REVIEW"))

    assert response.json()["status"] == "not_released"
    assert repo.upserts == 0
    assert api.calls == []


def test_ping_delivery_is_accepted_and_ignored(repo, api):
    """Кнопка Test в кабинете Apple: доставка должна получить 200."""
    response = send({"data": {"type": "webhookPingCreated", "id": "ping-1"}})

    assert response.status_code == 200
    assert response.json()["status"] == "not_released"
    assert repo.upserts == 0
    assert api.calls == []


def test_build_event_is_ignored(repo, api):
    response = send(
        {
            "data": {
                "type": "buildUploadStateUpdated",
                "attributes": {"oldValue": "PROCESSING", "newValue": "COMPLETE"},
            }
        }
    )

    assert response.json()["status"] == "not_released"
    assert repo.upserts == 0
    assert api.calls == []


def test_broken_json_is_accepted_and_ignored(repo, api):
    body = b"{not json"

    response = post(body, hex_signature(body))

    assert response.status_code == 200
    assert response.json() == {"status": "ignored"}


def test_release_without_version_id_alerts_and_does_not_write(repo, api, monkeypatch):
    """Состояние говорит «вышла», а ссылки на ресурс нет: дочитывать нечего, и
    Resend этого не починит — значит 200, но с пушем."""
    sent = []
    monkeypatch.setattr(
        "app.services.appstore_webhook.ntfy.notify",
        lambda title, message, **kwargs: sent.append(title),
    )

    response = send(delivery(version_id=""))

    assert response.status_code == 200
    assert response.json()["status"] == "bad_version"
    assert repo.upserts == 0
    assert api.calls == []
    assert sent == ["App Store: выпуск без id версии"]


def test_release_pointing_at_another_resource_is_not_followed(repo, api, monkeypatch):
    """В relationships.instance может приехать сборка — ходить за ней по адресу
    версии бессмысленно."""
    monkeypatch.setattr(
        "app.services.appstore_webhook.ntfy.notify",
        lambda title, message, **kwargs: None,
    )

    response = send(delivery(resource="builds"))

    assert response.json()["status"] == "bad_version"
    assert api.calls == []


def test_non_ios_release_is_not_written(repo, api):
    """Вебхук привязан к приложению, а не к платформе: событие про macOS-версию
    придёт сюда же, а пишем мы в строку iOS."""
    api.platform = "MAC_OS"

    response = send(delivery())

    assert response.status_code == 200
    assert response.json()["status"] == "other_platform"
    assert repo.upserts == 0
    assert api.calls == [VERSION_ID]


# --- что попадает в latest_version -----------------------------------------


def test_two_component_version_is_padded(repo, api):
    api.version = "2.7"

    response = send(delivery())

    assert response.json() == {"status": "updated", "version": "2.7.0"}
    assert repo.rows["ios"]["latest_version"] == "2.7.0"


def test_release_notes_cleared_on_new_version(repo, api):
    """Текст прошлого релиза не должен переехать на новую версию."""
    api.version = "2.7.0"

    send(delivery())

    assert repo.rows["ios"]["release_notes"] is None


def test_older_version_does_not_roll_back(repo, api):
    api.version = "2.5.0"

    response = send(delivery())

    assert response.json()["status"] == "not_newer"
    assert repo.rows["ios"]["latest_version"] == "2.6.0"
    assert repo.upserts == 0


def test_repeated_delivery_writes_once(repo, api):
    """Кнопка Resend в кабинете Apple: второй раз писать нечего."""
    api.version = "2.7.0"

    send(delivery())
    second = send(delivery())

    assert second.json()["status"] == "not_newer"
    assert repo.upserts == 1


def test_unparsable_version_alerts_and_does_not_write(repo, api, monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.services.appstore_webhook.ntfy.notify",
        lambda title, message, **kwargs: sent.append(title),
    )
    api.version = "осень"

    response = send(delivery())

    assert response.status_code == 200
    assert response.json()["status"] == "bad_version"
    assert repo.upserts == 0
    assert sent == ["App Store: не разобрана версия"]


def test_version_below_thresholds_alerts_and_does_not_write(api, monkeypatch):
    """Пороги выставили с запасом на будущий релиз — записать версию нельзя,
    чинит это человек, поэтому ntfy и 200 (пересылка ничего не даст)."""
    monkeypatch.setattr(app_settings, "APPSTORE_WEBHOOK_SECRET", SECRET)
    repository = FakeAppVersionRepository(
        {"ios": ios_row(latest_version=None, warn_below_version="9.9.9")}
    )
    app.dependency_overrides[get_appstore_webhook_service] = (
        lambda: AppStoreWebhookService(AppVersionService(repository))
    )
    sent = []
    monkeypatch.setattr(
        "app.services.appstore_webhook.ntfy.notify",
        lambda title, message, **kwargs: sent.append(title),
    )
    api.version = "2.7.0"

    try:
        response = send(delivery())
    finally:
        app.dependency_overrides.pop(get_appstore_webhook_service, None)

    assert response.status_code == 200
    assert response.json()["status"] == "conflict"
    assert repository.upserts == 0
    assert sent == ["App Store: версия конфликтует с порогами"]


def test_first_release_writes_when_nothing_stored(api, monkeypatch):
    monkeypatch.setattr(app_settings, "APPSTORE_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(app_settings, "MOBILE_IOS_LATEST_VERSION", "")
    repository = FakeAppVersionRepository()
    app.dependency_overrides[get_appstore_webhook_service] = (
        lambda: AppStoreWebhookService(AppVersionService(repository))
    )
    api.version = "1.0.0"

    try:
        response = send(delivery())
    finally:
        app.dependency_overrides.pop(get_appstore_webhook_service, None)

    assert response.json() == {"status": "updated", "version": "1.0.0"}
    assert repository.rows["ios"]["latest_version"] == "1.0.0"


# --- недоступные БД и App Store Connect API ---------------------------------


def test_db_failure_answers_503(api, monkeypatch):
    """503, а не 200: Failed в кабинете Apple и кнопка Resend — единственный
    способ не потерять релиз."""
    monkeypatch.setattr(app_settings, "APPSTORE_WEBHOOK_SECRET", SECRET)
    app.dependency_overrides[get_appstore_webhook_service] = (
        lambda: AppStoreWebhookService(AppVersionService(BrokenRepository()))
    )

    try:
        response = send(delivery())
    finally:
        app.dependency_overrides.pop(get_appstore_webhook_service, None)

    assert response.status_code == 503


def test_unreachable_asc_api_answers_503(repo, api):
    """Сеть отвалилась на пути за номером версии — пересылать доставку есть
    смысл, поэтому 503, а не проглоченный 200."""
    api.error = AppStoreApiError("App Store Connect API недоступен")

    response = send(delivery())

    assert response.status_code == 503
    assert repo.upserts == 0


def test_missing_api_key_answers_503(repo, api):
    """Ключ не смонтирован: релиз не потерян, доставка становится Failed и
    пересылается кнопкой, когда ключ появится."""
    api.error = AppStoreApiNotConfigured("Ключ App Store Connect API не настроен")

    response = send(delivery())

    assert response.status_code == 503
    assert repo.upserts == 0


# --- разбор payload ---------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2.7.0", "2.7.0"),
        ("2.7", "2.7.0"),
        ("3", "3.0.0"),
        (" 2.7.0 ", "2.7.0"),
        ("2.07", "2.7.0"),
        ("2.7.0-rc1", "2.7.0"),
        ("2.7.0+build9", "2.7.0"),
        ("2.7.0.1", None),
        ("2..1", None),
        ("осень", None),
        ("", None),
        (None, None),
    ],
)
def test_normalize_version(raw, expected):
    assert normalize_version(raw) == expected


def test_webhook_is_mounted_outside_versioning():
    """Адрес вбит в кабинете Apple: версия в нём означала бы, что смена latest
    ломает уже настроенный вебхук."""
    paths = {route.path for route in flat_routes(app.routes)}

    assert URL in paths
    assert "/api/v1/appstoreconnect" not in paths


def test_thresholds_conflict_raises_from_service():
    """Страховка на случай, если проверку порядка порогов вынесут из сервиса:
    ручка полагается на то, что это HTTPException."""
    service = AppVersionService(
        FakeAppVersionRepository({"ios": ios_row(warn_below_version="9.9.9")})
    )

    with pytest.raises(HTTPException):
        import asyncio

        from app.models.app_version import AppVersionSettingsUpdate

        asyncio.run(
            service.update_settings(
                MobilePlatform.ios,
                AppVersionSettingsUpdate(latest_version="2.7.0"),
                admin_id=None,
            )
        )
