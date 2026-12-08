"""Клиент App Store Connect API: номер версии по её id.

Нужен ровно для одного. Доставка вебхука (`POST /api/appstoreconnect`) сообщает,
что версия перешла в новое состояние, но **номера версии в ней нет** — только
имена события и состояния плюс ссылка на ресурс:

    "data": {"type": "appStoreVersionAppVersionStateUpdated",
             "attributes": {"oldValue": "WAITING_FOR_REVIEW",
                            "newValue": "IN_REVIEW"},
             "relationships": {"instance": {"data": {"type": "appStoreVersions",
                                                     "id": "5981c24c-..."}}}}

Это подтверждено живой доставкой 2026-09-11. Первая реализация искала
`versionString` рекурсивно по всему payload, не находила никогда и уводила
КАЖДОЕ событие, включая выпуск в магазин, в `not_released` — то есть релиз молча
не доезжал, а в кабинете Apple доставка при этом числилась успешной. Худший из
отказов: его некому заметить.

**Авторизация — JWT ES256 на ключе `.p8`.** Форма претензий совпадает с той,
которой пользуется релизный пайплайн приложения
(`buildshop-app/.github/scripts/release_notes.py`): `iss` — issuer id, `kid` в
заголовке — key id, `aud` — `appstoreconnect-v1`. Ключ тот же самый, и прав ему
хватает с запасом: им версии отправляют на ревью, а здесь их только читают.

`iat` сдвинут на минуту назад — так делает spaceship у fastlane. Убежавшие
вперёд часы иначе дают 401 на ровном месте, а отличить его от негодного ключа
по ответу Apple невозможно: текст один и тот же на все причины.

Токен не кешируется: подпись ES256 стоит доли миллисекунды, а доставок тут
единицы в неделю. Кеш добавил бы состояние и вопрос «протух ли», не выиграв
ничего.
"""
from __future__ import annotations

import time

import httpx
import jwt

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.appstore_api")

_client: httpx.AsyncClient | None = None

_AUDIENCE = "appstoreconnect-v1"
# Запас назад на расхождение часов (spaceship/connect_api/token.rb у fastlane).
_IAT_SKEW_SECONDS = 60


class AppStoreApiNotConfigured(RuntimeError):
    """Ключ ASC API не смонтирован — дочитать номер версии нечем."""


class AppStoreApiError(RuntimeError):
    """API недоступен или ответил ошибкой."""


async def init_client() -> None:
    """Поднимает общий HTTP-клиент на время жизни приложения.

    Соединение на старте не проверяется намеренно: у ключа нет «пинга», а
    недоступный ASC API не должен мешать сервису подняться — он нужен только в
    момент доставки вебхука.
    """
    global _client
    if _client is not None:
        return
    _client = httpx.AsyncClient(
        base_url=settings.APPSTORE_API_BASE_URL,
        timeout=settings.APPSTORE_API_TIMEOUT_SECONDS,
    )


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


def is_configured() -> bool:
    """Все три части ключа на месте. Порознь они бесполезны."""
    return bool(
        settings.APPSTORE_API_KEY_ID
        and settings.APPSTORE_API_ISSUER_ID
        and settings.APPSTORE_API_PRIVATE_KEY
    )


def _token() -> str:
    key = settings.APPSTORE_API_PRIVATE_KEY
    if not is_configured():
        raise AppStoreApiNotConfigured(
            "Ключ App Store Connect API не настроен: нужны APPSTORE_API_KEY_ID, "
            "APPSTORE_API_ISSUER_ID и APPSTORE_API_PRIVATE_KEY"
        )
    if "BEGIN PRIVATE KEY" not in key:
        # Ровно эта ошибка встречается на деплое: в секрет кладут отпечаток или
        # путь вместо содержимого .p8. Без проверки она выглядит как 401 от
        # Apple, то есть как «ключ отозвали».
        raise AppStoreApiNotConfigured(
            "APPSTORE_API_PRIVATE_KEY не похож на .p8: нужно СОДЕРЖИМОЕ файла "
            "целиком, вместе со строками BEGIN/END"
        )

    now = int(time.time())
    return jwt.encode(
        {
            "iss": settings.APPSTORE_API_ISSUER_ID,
            "iat": now - _IAT_SKEW_SECONDS,
            "exp": now + settings.APPSTORE_API_TOKEN_TTL_SECONDS,
            "aud": _AUDIENCE,
        },
        key,
        algorithm="ES256",
        headers={"kid": settings.APPSTORE_API_KEY_ID, "typ": "JWT"},
    )


async def fetch_version(version_id: str) -> dict:
    """`attributes` ресурса `appStoreVersions` — там `versionString` и `platform`.

    Id приезжает прямо в доставке (`relationships.instance.data.id`), поэтому
    приложение по bundle id искать не нужно — в отличие от релизного пайплайна,
    который начинает с `/v1/apps`.

    Любой сбой — исключение: роутер превращает его в 503, доставка становится
    Failed в кабинете Apple и пересылается кнопкой Resend. Это единственный
    способ не потерять релиз, когда API недоступен.
    """
    if _client is None:
        await init_client()

    try:
        response = await _client.get(
            f"/v1/appStoreVersions/{version_id}",
            headers={"Authorization": f"Bearer {_token()}"},
        )
    except httpx.HTTPError as exc:
        logger.error("ASC API недоступен | version_id=%s error=%r", version_id, exc)
        raise AppStoreApiError(f"App Store Connect API недоступен: {exc!r}") from exc

    if response.status_code != 200:
        # Тело пишем в лог целиком: Apple отвечает одним и тем же текстом на
        # протухший токен, отозванный ключ и чужое приложение, и разобраться
        # можно только по коду плюс контексту доставки.
        logger.error(
            "ASC API вернул ошибку | version_id=%s status=%s body=%s",
            version_id,
            response.status_code,
            response.text[:500],
        )
        raise AppStoreApiError(
            f"App Store Connect API ответил {response.status_code}"
        )

    data = (response.json() or {}).get("data") or {}
    attributes = data.get("attributes") or {}
    if not attributes:
        raise AppStoreApiError(
            f"В ответе ASC API нет attributes для версии {version_id}"
        )
    return attributes


# --------------------------------------------------------------------------
# Отчёты аналитики: установки и удаления по суткам.
#
# Цепочка у Apple четырёхэтажная, и короче она не бывает:
#
#     analyticsReportRequests  — подписка на отчёты, создаётся ОДИН РАЗ
#       -> reports             — каталог из ~180 отчётов, отдаётся сразу
#         -> instances         — готовый срез за сутки (приезжает через 24-48 ч)
#           -> segments        — сам файл, .txt.gz по подписанной ссылке
#
# Первый этаж — единственная запись во всём клиенте, и повторять её нельзя:
# каждый POST заводит в аккаунте ещё одну подписку, а увидеть их можно только
# из этого же API. Поэтому id оседает в mydb.app_store_report_state, а сервис
# перед созданием всегда читает список.
# --------------------------------------------------------------------------

#: Подписка, по которой Apple кладёт новый суточный срез каждый день.
ONGOING = "ONGOING"
#: Разовая выгрузка всей доступной истории.
ONE_TIME_SNAPSHOT = "ONE_TIME_SNAPSHOT"


async def _json(method: str, path: str, **kwargs) -> dict:
    """Запрос к ASC API с общей обработкой отказа.

    Тело ошибки уходит в лог целиком по той же причине, что и у `fetch_version`:
    Apple отвечает одинаково на протухший токен, отозванный ключ и нехватку
    роли, и различить их можно только по коду плюс контексту вызова.

    **WARNING, а не ERROR.** Этим путём ходит только часовая тянучка отчётов, и
    Analytics Reports API у Apple то и дело отвечает таймаутом или 401 на тот же
    ключ, который через час снова работает (API-3C: 42 события за две недели при
    живых данных). Отказ один раз — повод повторить, а не новость: тянучка сама
    поднимает ERROR, когда источник молчит несколько заходов подряд
    (`services/store_installs.py`). ERROR отсюда давал бы по два события на
    каждый случайный сбой, и настоящий отказ тонул бы в них.
    """
    if _client is None:
        await init_client()

    try:
        response = await _client.request(
            method, path, headers={"Authorization": f"Bearer {_token()}"}, **kwargs
        )
    except httpx.HTTPError as exc:
        logger.warning("ASC API недоступен | %s %s error=%r", method, path, exc)
        raise AppStoreApiError(f"App Store Connect API недоступен: {exc!r}") from exc

    if response.status_code not in (200, 201):
        logger.warning(
            "ASC API вернул ошибку | %s %s status=%s body=%s",
            method,
            path,
            response.status_code,
            response.text[:500],
        )
        raise AppStoreApiError(
            f"App Store Connect API ответил {response.status_code} на {path}"
        )
    return response.json() or {}


async def list_report_requests(app_id: str) -> list[dict]:
    """Уже заведённые подписки на отчёты приложения."""
    data = await _json(
        "GET", f"/v1/apps/{app_id}/analyticsReportRequests", params={"limit": 50}
    )
    return data.get("data") or []


async def create_report_request(app_id: str, access_type: str) -> dict:
    """Заводит подписку. Зовётся, только когда такой в списке нет.

    Кроме `accessType` у ресурса атрибутов нет: `name` Apple отвергает с 409
    ENTITY_ERROR.ATTRIBUTE.UNKNOWN. Роль ключа нужна Admin — при более низкой
    придёт 403, хотя читать уже готовые отчёты тому же ключу разрешено.
    """
    body = {
        "data": {
            "type": "analyticsReportRequests",
            "attributes": {"accessType": access_type},
            "relationships": {"app": {"data": {"type": "apps", "id": app_id}}},
        }
    }
    data = await _json("POST", "/v1/analyticsReportRequests", json=body)
    return data.get("data") or {}


async def list_reports(request_id: str) -> list[dict]:
    """Каталог отчётов подписки: ~180 штук, отдаётся сразу после создания.

    Наличие отчёта в каталоге НЕ значит, что данные готовы: файлы приезжают
    инстансами, и до первого из них каталог выглядит точно так же.
    """
    data = await _json(
        "GET",
        f"/v1/analyticsReportRequests/{request_id}/reports",
        params={"limit": 200},
    )
    return data.get("data") or []


async def list_report_instances(
    report_id: str, granularity: str = "DAILY"
) -> list[dict]:
    """Готовые срезы отчёта. `processingDate` — сутки, за которые он посчитан.

    Все страницы, а не первая: у снапшота истории срез на каждые сутки жизни
    приложения, и 200 — потолок одной страницы Apple, а не их число. Без
    `links.next` хвост истории молча не доехал бы никогда.
    """
    data = await _json(
        "GET",
        f"/v1/analyticsReports/{report_id}/instances",
        params={"filter[granularity]": granularity, "limit": 200},
    )
    instances = list(data.get("data") or [])
    next_url = (data.get("links") or {}).get("next")
    while next_url:
        # Ссылка абсолютная и уже с параметрами; httpx берёт её как есть, мимо
        # base_url.
        data = await _json("GET", next_url)
        instances.extend(data.get("data") or [])
        next_url = (data.get("links") or {}).get("next")
    return instances


async def list_instance_segments(instance_id: str) -> list[dict]:
    """Файлы среза: `url` (подписанная, живёт недолго), `sizeInBytes`."""
    data = await _json("GET", f"/v1/analyticsReportInstances/{instance_id}/segments")
    return data.get("data") or []


async def download_segment(url: str) -> bytes:
    """Качает файл среза.

    Своим клиентом, а не общим: ссылка ведёт не на `api.appstoreconnect.apple.com`,
    к которому общий клиент привязан base_url'ом, она уже подписана, и наш
    `Authorization` ей не нужен — с чужим заголовком хранилище отвечает отказом.
    """
    try:
        async with httpx.AsyncClient(
            timeout=settings.APPSTORE_API_TIMEOUT_SECONDS * 4, follow_redirects=True
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise AppStoreApiError(f"Файл отчёта не скачался: {exc!r}") from exc

    if response.status_code != 200:
        raise AppStoreApiError(f"Файл отчёта не скачался: статус {response.status_code}")
    return response.content
