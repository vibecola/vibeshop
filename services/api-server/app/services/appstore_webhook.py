"""Вебхук App Store Connect: выпуск новой версии → `mydb.mobile_app_versions`.

Что делает ручка, к которой это привязано: узнаёт от Apple, что версия
приложения вышла в App Store, и подставляет её номер в `latest_version` для
iOS — ту самую строку, которую отдаёт `GET /api/app/version` и по которой
клиент решает, показывать ли «доступно обновление».

**Номера версии в доставке нет.** Это главное, что выяснилось живой доставкой
2026-09-11: Apple присылает только имена события и состояния плюс ссылку на
ресурс.

    {"data": {"type": "appStoreVersionAppVersionStateUpdated",
              "attributes": {"oldValue": "WAITING_FOR_REVIEW",
                             "newValue": "IN_REVIEW",
                             "timestamp": "..."},
              "relationships": {"instance": {"data": {"type": "appStoreVersions",
                                                      "id": "5981c24c-..."}}}}}

Поэтому `versionString` дочитывается запросом к API по этому id
(`app/clients/appstore_api.py`). Первая реализация искала номер рекурсивно
внутри самого payload — и не находила никогда, уводя КАЖДОЕ событие, включая
выпуск, в `not_released`. В кабинете Apple доставка при этом числилась
успешной, так что заметить потерю релиза было некому.

**Решение принимается по состоянию, а не по типу события.** Тип пишется в лог,
но ни на что не влияет: он живёт в `data.type`, его написание Apple меняла
(`APP_STORE_VERSION_APP_VERSION_STATE_UPDATED` в одних источниках,
`appStoreVersionAppVersionStateUpdated` в живой доставке), а промах по строке
означал бы молча не доехавший релиз. Состояние же ни с чем не спутать.

Состояние лежит в `attributes.newValue` — не `state` и не `appVersionState`:
последние два имени верны для РЕСУРСА `appStoreVersions`, который отдаёт API, а
не для тела вебхука. Их легко перепутать, потому что в одном сценарии
встречаются оба.

**Ничего, кроме выпуска, до API не доезжает**: ревью, билды, отзывы TestFlight и
Ping от кнопки Test заканчиваются `not_released` и ответом 200, не потратив
ни одного запроса к Apple.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.clients import appstore_api, ntfy
from app.models.activity import ActivityActorKind
from app.models.app_version import AppVersionSettingsUpdate, MobilePlatform
from app.models.appstore_webhook import AppStoreEventAction, AppStoreEventResult
from app.services.app_versions import AppVersionService
from app.utils.app_version import parse_version
from app.utils.logging import get_logger

logger = get_logger("services.appstore_webhook")

# Состояния, означающие «приложение уже в магазине». Два написания одного и того
# же: READY_FOR_SALE — прежнее имя, READY_FOR_DISTRIBUTION — нынешнее. Какое
# приедет, проверится первым релизом; лишнее в множестве не стоит ничего,
# отсутствие нужного стоит пропущенного релиза.
#
# PENDING_DEVELOPER_RELEASE выпуском НЕ считается намеренно: версия одобрена, но
# в магазин её ещё не выпустили, и обещать клиенту обновление, которое нельзя
# скачать, нельзя.
_RELEASED_STATES = frozenset({"READY_FOR_DISTRIBUTION", "READY_FOR_SALE"})

# Тип ресурса, к которому привязано событие о версии. Проверяется, потому что в
# relationships.instance может приехать сборка или локализация — у тех же
# вебхуков есть события про билды, и дочитывать их по адресу версии бессмысленно.
_VERSION_RESOURCE = "appStoreVersions"

# Платформа ресурса. Вебхук привязан к ПРИЛОЖЕНИЮ, а не к платформе, поэтому
# событие про macOS/tvOS-версию того же приложения придёт сюда же — а пишем мы
# в строку iOS.
_IOS_PLATFORM = "IOS"


def _version_id(data: dict[str, Any]) -> str:
    """Id ресурса `appStoreVersions` из relationships доставки."""
    instance = ((data.get("relationships") or {}).get("instance") or {}).get("data") or {}
    if str(instance.get("type") or "").strip() != _VERSION_RESOURCE:
        return ""
    return str(instance.get("id") or "").strip()


def normalize_version(raw: str | None) -> str | None:
    """`versionString` от Apple → строгий `X.Y.Z`; None, если это не версия.

    Apple разрешает версию из двух частей («2.7»), а наша модель и CHECK в
    `mydb.mobile_app_versions` требуют трёх — без дополнения нулями такое
    событие отвергалось бы валидацией и релиз терялся бы на ровном месте.

    Ведущие нули убираются («2.07» → «2.7»): CHECK принял бы оба написания, и
    тогда одна и та же версия лежала бы в базе в двух видах, а сравнение
    «выше/ниже» всё равно идёт по числам.
    """
    if not raw:
        return None
    core = raw.strip().split("+", 1)[0].split("-", 1)[0]
    parts = core.split(".")
    if not (1 <= len(parts) <= 3) or not all(p.isdigit() for p in parts):
        return None
    parts += ["0"] * (3 - len(parts))
    return ".".join(str(int(p)) for p in parts)


def _is_newer(candidate: str, current: str | None) -> bool:
    """Строго ли `candidate` выше текущей версии. Пустая текущая — да."""
    new = parse_version(candidate)
    if new is None:
        return False
    old = parse_version(current)
    if old is None:
        return True
    return new > old


class AppStoreWebhookService:
    """Одна доставка вебхука → решение о `latest_version`."""

    def __init__(self, versions: AppVersionService):
        self.versions = versions

    async def handle(self, payload: dict) -> AppStoreEventResult:
        data = payload.get("data") or {}
        event_type = str(data.get("type") or "").strip()
        attributes = data.get("attributes") or {}
        state = str(attributes.get("newValue") or "").strip().upper()

        if state not in _RELEASED_STATES:
            logger.info(
                "App Store Connect: событие не про выпуск | type=%s state=%s",
                event_type or "-",
                state or "-",
            )
            return AppStoreEventResult(
                action=AppStoreEventAction.not_released,
                detail=f"{event_type or '-'}/{state or '-'}",
            )

        version_id = _version_id(data)
        if not version_id:
            # Состояние говорит «вышла», а дочитывать нечего: это либо смена
            # формы payload, либо событие про другой ресурс. Resend не поможет,
            # поэтому 200 — но с пушем, иначе релиз потеряется молча.
            logger.error(
                "App Store Connect: выпуск без id версии | type=%s state=%s",
                event_type or "-",
                state,
            )
            ntfy.notify(
                "App Store: выпуск без id версии",
                f"Событие {event_type or '-'} со статусом {state} не содержит "
                f"ссылки на appStoreVersions — latest_version придётся "
                f"выставить руками.",
            )
            return AppStoreEventResult(
                action=AppStoreEventAction.bad_version, detail=f"{event_type or '-'}/{state}"
            )

        # Сеть. Отказ поднимается исключением и превращается роутером в 503:
        # доставка станет Failed в кабинете Apple, и её можно переслать кнопкой
        # Resend. Молчаливое 200 потеряло бы релиз навсегда.
        version_attributes = await appstore_api.fetch_version(version_id)

        platform = str(version_attributes.get("platform") or "").strip().upper()
        if platform and platform != _IOS_PLATFORM:
            logger.info(
                "App Store Connect: выпуск не для iOS | platform=%s version_id=%s",
                platform,
                version_id,
            )
            return AppStoreEventResult(
                action=AppStoreEventAction.other_platform, detail=platform
            )

        raw_version = version_attributes.get("versionString")
        version = normalize_version(raw_version)
        if version is None:
            # Записать нечего, и повтор доставки этого не починит. Тихо
            # проглотить нельзя: релиз состоялся, а latest_version остался
            # прежним — приложение перестанет предлагать обновление.
            logger.error(
                "App Store Connect: не разобрать версию %r | type=%s",
                raw_version,
                event_type or "-",
            )
            ntfy.notify(
                "App Store: не разобрана версия",
                f"Релиз состоялся, но versionString={raw_version!r} не приводится "
                f"к X.Y.Z — latest_version придётся выставить руками.",
            )
            return AppStoreEventResult(
                action=AppStoreEventAction.bad_version, detail=str(raw_version)
            )

        current = await self.versions.get_settings(MobilePlatform.ios)
        if not _is_newer(version, current.latest_version):
            # Доставки приходят не по порядку, а в кабинете Apple есть кнопка
            # Resend — событие о старой версии не должно откатить порог назад.
            # Это же делает повтор бесшумным: второй раз ничего не пишется.
            logger.info(
                "App Store Connect: версия %s не выше текущей %s — пропуск",
                version,
                current.latest_version or "-",
            )
            return AppStoreEventResult(
                action=AppStoreEventAction.not_newer, version=version
            )

        try:
            # Через сервис, а не в репозиторий: там обнуление release_notes при
            # смене версии (текст прошлого релиза не должен переехать на новый)
            # и проверка порядка порогов. admin_id=None — админа здесь нет.
            await self.versions.update_settings(
                MobilePlatform.ios,
                AppVersionSettingsUpdate(latest_version=version),
                admin_id=None,
                actor_kind=ActivityActorKind.SERVICE,
                actor_label="appstore-connect",
            )
        except HTTPException as e:
            # Пороги warn/block оказались выше выпущенной версии — так бывает,
            # если их выставили руками с запасом на будущий релиз. Чинится
            # только человеком, поэтому ntfy; ответ Apple всё равно 200 —
            # пересылать доставку бессмысленно.
            logger.error(
                "App Store Connect: версия %s конфликтует с порогами | %s",
                version,
                e.detail,
            )
            ntfy.notify(
                "App Store: версия конфликтует с порогами",
                f"Вышла {version}, но записать её не вышло: {e.detail}. "
                f"Поправьте пороги обновления в админке.",
            )
            return AppStoreEventResult(
                action=AppStoreEventAction.conflict,
                version=version,
                detail=str(e.detail),
            )

        logger.info(
            "App Store Connect: latest_version iOS = %s (было %s) | type=%s",
            version,
            current.latest_version or "-",
            event_type or "-",
        )
        return AppStoreEventResult(action=AppStoreEventAction.updated, version=version)
