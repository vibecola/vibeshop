"""Опрос Google Play: раскатанная версия Android → `mydb.mobile_app_versions`.

Зеркало вебхука App Store Connect для второй платформы, но устроенное иначе по
одной причине: **у Play нет вебхука о выпуске**. Apple сообщает о релизе сама,
Play приходится спрашивать по расписанию — отсюда цикл, а не ручка.

**Выпуском считается только `status == "completed"`** — релиз, раскатанный на
100% пользователей. Поэтапный раскат (`inProgress` с долей вроде 0.05) выпуском
не считается: большинству Play всё ещё отдаёт старую сборку, а приложение уже
звало бы обновляться. Это то же решение, что и `PENDING_DEVELOPER_RELEASE` у
Apple — обещать обновление, которого нельзя скачать, нельзя. Практика совпадает
с политикой: релизный пайплайн приложения публикует с `status: completed` и без
`userFraction` вовсе, так что задержки у этого правила нет.

**Номер версии достаётся из свободного текста.** В треке нет versionName —
только `versionCodes` (числа) и `name`. На живых данных там чистый semver
(«2.6.69»), потому что пайплайн не задаёт `releaseName` и Play подставляет
versionName сборки. Но поле правится руками из Play Console, поэтому разбор
здесь терпимый (вытащить номер из начала строки), а не строгий, и при неудаче
уходит ntfy: релиз состоялся, а `latest_version` остался старым — это ровно тот
отказ, который иначе никто не заметит.

Разбор намеренно **не переиспользован** из `services/appstore_webhook.py`:
у Apple на входе типизированное поле `versionString`, и строгость там — защита
от мусора в БД; здесь на входе человеческий текст, и нужна выборка номера из
него. Одна функция на два разных входа со временем стала бы кучей флагов.
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException

from app.clients import google_play, ntfy
from app.models.activity import ActivityActorKind
from app.models.app_version import AppVersionSettingsUpdate, MobilePlatform
from app.services.app_versions import AppVersionService
from app.utils.app_version import parse_version
from app.utils.logging import get_logger

logger = get_logger("services.play_versions")

_COMPLETED = "completed"

# Номер в начале строки: «2.6.69», «v2.6.69», «2.6.69 (78)», «2.6.69 — хотфикс».
_VERSION_RE = re.compile(r"^\s*v?(\d+(?:\.\d+){0,2})\b")


def extract_version(name: str | None) -> str | None:
    """Свободный текст релиза → строгий `X.Y.Z`; None, если номера там нет."""
    if not name:
        return None
    match = _VERSION_RE.match(name)
    if match is None:
        return None
    parts = match.group(1).split(".")
    parts += ["0"] * (3 - len(parts))
    return ".".join(str(int(p)) for p in parts)


def pick_released(releases: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Раскатанный релиз; при нескольких — с наибольшим versionCode.

    Несколько `completed` в треке бывают: Play оставляет прежний релиз рядом с
    новым, пока тот не вытеснит его полностью. Брать первый попавшийся значило
    бы иногда откатывать `latest_version` назад.
    """
    completed = [r for r in releases if str(r.get("status") or "").strip() == _COMPLETED]
    if not completed:
        return None

    def top_code(release: dict[str, Any]) -> int:
        codes = [int(c) for c in (release.get("versionCodes") or []) if str(c).isdigit()]
        return max(codes) if codes else 0

    return max(completed, key=top_code)


class PlayVersionService:
    """Один проход опроса: что в Play → что в `latest_version` для Android."""

    def __init__(self, versions: AppVersionService, fetch=None):
        self.versions = versions
        # Подменяется в тестах: сеть в наборе не нужна, а решение проверять надо.
        self._fetch = fetch or google_play.fetch_production_releases

    async def sync_once(self) -> str | None:
        """Версия, которую записали, или None, если писать было нечего."""
        releases = await self._fetch()
        release = pick_released(releases)
        if release is None:
            logger.info("Google Play: раскатанного релиза в треке нет — пропуск")
            return None

        name = release.get("name")
        version = extract_version(name)
        if version is None:
            logger.error("Google Play: не разобрать версию из %r", name)
            ntfy.notify(
                "Google Play: не разобран номер версии",
                f"Релиз раскатан, но из названия {name!r} не вытащить X.Y.Z — "
                f"latest_version для Android придётся выставить руками.",
            )
            return None

        current = await self.versions.get_settings(MobilePlatform.android)
        new = parse_version(version)
        old = parse_version(current.latest_version)
        if new is None or (old is not None and new <= old):
            # Опрос идёт каждые полчаса, так что «не выше текущей» — обычное
            # состояние между релизами, а не ошибка. Молча и без записи.
            return None

        try:
            await self.versions.update_settings(
                MobilePlatform.android,
                AppVersionSettingsUpdate(latest_version=version),
                admin_id=None,
                actor_kind=ActivityActorKind.SYSTEM,
                actor_label="google-play",
            )
        except HTTPException as e:
            # Пороги warn/block выставили с запасом на будущий релиз. Чинит
            # человек, поэтому ntfy; повторять пуш каждые полчаса не даёт
            # кулдаун в цикле.
            logger.error(
                "Google Play: версия %s конфликтует с порогами | %s", version, e.detail
            )
            ntfy.notify(
                "Google Play: версия конфликтует с порогами",
                f"Раскатана {version}, но записать её не вышло: {e.detail}. "
                f"Поправьте пороги обновления в админке.",
            )
            return None

        logger.info(
            "Google Play: latest_version Android = %s (было %s)",
            version,
            current.latest_version or "-",
        )
        return version
