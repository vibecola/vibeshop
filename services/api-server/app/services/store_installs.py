"""Тянучка установок из магазинов: App Store и Google Play → mydb.

Почему тянучка, а не запрос на лету. Оба магазина отдают **файлы, раз в сутки**:
Apple — суточный срез, который надо дождаться, скачать и разжать, Google —
месячный CSV на весь месяц целиком. Считать это в момент открытия экрана
значило бы качать мегабайты на каждое нажатие фильтра.

**Установки iOS — из отчёта загрузок, удаления — из отчёта установок.** У
Apple два отчёта: «App Downloads» и «App Store Installation and Deletion».
Сначала числа брались из второго, чтобы мера совпадала с Daily Device Installs
у Google, и это оказалось ошибкой другого рода: установки и удаления Apple
собирает **с устройств**, и только тех, чей владелец разрешил передавать
аналитику разработчикам. Живой срез 2026-09-26: за 09.07–17.09 «App Downloads»
дал 142 первые загрузки — ровно число App Store Connect, — а отчёт установок
за его же дни 16, и ни одной строки Auto-update. Экран показывал каждую девятую
установку. Первые загрузки, повторные и восстановления поэтому берутся из
отчёта загрузок — его считает сам магазин, по всем. Удалений там нет, и они
остаются из отчёта установок, со всё той же выборкой согласившихся.

**Разбор идёт по именам колонок из заголовка файла, а не по их порядку.**
Состав колонок у Apple документацией не подтверждается (страницы рендерятся
скриптом), а у Google он менялся на живых аккаунтах. Позиционный разбор в таком
месте однажды молча запишет в «установки» чужую колонку, и заметить это будет
неоткуда: числа останутся правдоподобными. Незнакомый заголовок — отказ с
`UnknownReportFormat`, а не догадка: пустой экран чинят, неверный график нет.
"""
from __future__ import annotations

import csv
import gzip
import io
from datetime import UTC, date, datetime, timedelta

from app.clients import appstore_api, play_reports
from app.clients.google_play import GooglePlayError, GooglePlayNotConfigured
from app.config import settings
from app.repositories.store_installs import StoreInstallsRepository
from app.utils.logging import get_logger

logger = get_logger("services.store_installs")

SOURCE_APP_STORE = "app_store"
SOURCE_APP_STORE_SNAPSHOT = "app_store_snapshot"
SOURCE_GOOGLE_PLAY = "google_play"

#: Строки состояния отчёта установок — только ради удалений, см. заголовок.
SOURCE_APP_STORE_DELETIONS = "app_store_deletions"
SOURCE_APP_STORE_DELETIONS_SNAPSHOT = "app_store_deletions_snapshot"

#: Отчёты Apple. Имена точные: рядом в каталоге лежат их `Detailed`-двойники с
#: теми же числами в разрезах.
APPLE_DOWNLOADS_REPORT = "App Downloads Standard"
APPLE_DELETIONS_REPORT = "App Store Installation and Deletion Standard"

#: Потолок срезов за один заход. Первый заход после снапшота видит всю историю
#: сразу, а каждый срез — отдельное скачивание; цикл повторяется, и остаток
#: доедет следующим заходом.
MAX_INSTANCES_PER_RUN = 40
MAX_SNAPSHOT_INSTANCES_PER_RUN = 400

#: Неудачных заходов подряд до ERROR: цикл часовой, это шесть часов без данных.
ALERT_AFTER_FAILURES = 6

# Имена колонок. Первое совпадение выигрывает, регистр и пробелы не важны.
_APPLE_DATE = ("date",)
_APPLE_COUNTS = ("counts", "count")
_APPLE_EVENT = ("event",)
_APPLE_DOWNLOAD_TYPE = ("download type",)
_PLAY_DATE = ("date",)
_PLAY_PACKAGE = ("package name",)
_PLAY_INSTALLS = ("daily device installs",)
#: Удаления — сперва «Daily User Uninstalls»: «Daily Device Uninstalls» в живом
#: файле есть, но Google её больше не заполняет (27.10.2026 — нули за сентябрь
#: и октябрь при 14 и 19 удалениях пользователей). Первое совпадение выигрывает,
#: так что файл без пользовательской колонки по-прежнему читает устройства.
_PLAY_DELETIONS = ("daily user uninstalls", "daily device uninstalls")
_PLAY_DEVICES = ("active device installs",)


class UnknownReportFormat(RuntimeError):
    """Заголовок файла не разобран — писать числа нечем и нельзя."""


def _column(header: list[str], names: tuple[str, ...]) -> int | None:
    lowered = [h.strip().lower().lstrip("﻿") for h in header]
    for name in names:
        if name in lowered:
            return lowered.index(name)
    return None


def _number(value: str) -> int:
    """Число из ячейки. Разделители тысяч у обоих магазинов встречаются."""
    cleaned = value.strip().replace(",", "").replace(" ", "").replace(" ", "")
    if not cleaned or cleaned == "-":
        return 0
    return int(float(cleaned))


def _day(value: str) -> date:
    return datetime.strptime(value.strip()[:10], "%Y-%m-%d").date()


def _apple_rows(text: str, required: dict[str, tuple[str, ...]]):
    """Строки TSV Apple как словари нужных колонок; незнакомый заголовок — отказ."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return
    header = lines[0].split("\t")
    at = {key: _column(header, names) for key, names in required.items()}
    # В сообщении — имена колонок, как их ищут в файле, а не ключи разбора.
    missing = [" / ".join(required[key]) for key, index in at.items() if index is None]
    if missing:
        raise UnknownReportFormat(
            f"В отчёте Apple нет колонок: {', '.join(missing)}. Заголовок: {header[:14]}"
        )
    for line in lines[1:]:
        cells = line.split("\t")
        try:
            yield {
                "day": _day(cells[at["date"]]),
                "count": _number(cells[at["counts"]]),
                **{
                    key: cells[index].strip().lower()
                    for key, index in at.items()
                    if key not in ("date", "counts")
                },
            }
        except (IndexError, ValueError):
            continue


def parse_apple_downloads(text: str) -> dict[date, dict]:
    """Суточный срез «App Downloads» (TSV) → установки и первые загрузки по датам.

    Файл «длинный»: строка на сочетание измерений, число в `Counts`, что именно
    скачано — в `Download Type`: «First-time download», «Redownload», «Restore»
    — приложение появилось на устройстве, «Manual update» / «Auto-update» —
    обновление, и его здесь нет вовсе (без этой колонки обновления, которых в
    файле 95%, стали бы установками — отсюда отказ). `first_downloads` — ровно
    «Первые загрузки» App Store Connect; `installs` — все три вида вместе.

    Срез назван суточным, но внутри бывает несколько дат (у снапшота — вся
    история), поэтому дата берётся из строки, а не из имени среза. Сутки,
    где были одни обновления, есть с нулём: файл за них пришёл.
    """
    days: dict[date, dict] = {}
    for row in _apple_rows(
        text,
        {"date": _APPLE_DATE, "counts": _APPLE_COUNTS, "kind": _APPLE_DOWNLOAD_TYPE},
    ):
        bucket = days.setdefault(row["day"], {"installs": 0, "first_downloads": 0})
        if "update" in row["kind"]:
            continue
        bucket["installs"] += row["count"]
        if "first" in row["kind"]:
            bucket["first_downloads"] += row["count"]
    return days


def parse_apple_deletions(text: str) -> dict[date, dict]:
    """Суточный срез «Installation and Deletion» (TSV) → удаления по датам.

    Установки из этого файла не берутся: он собран только с устройств, где
    разрешили передавать аналитику, см. заголовок модуля.
    """
    days: dict[date, dict] = {}
    for row in _apple_rows(
        text, {"date": _APPLE_DATE, "counts": _APPLE_COUNTS, "event": _APPLE_EVENT}
    ):
        bucket = days.setdefault(row["day"], {"deletions": 0})
        if "delet" in row["event"] or "uninstall" in row["event"]:
            bucket["deletions"] += row["count"]
    return days


def parse_play_report(text: str) -> dict[date, dict]:
    """Месячный CSV Google Play → числа по датам.

    Файл «широкий»: строка на сутки, счётчики по колонкам. Строки чужих пакетов
    отбрасываются — в бакете аккаунта лежат отчёты всех приложений.
    """
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return {}

    header = rows[0]
    date_at = _column(header, _PLAY_DATE)
    installs_at = _column(header, _PLAY_INSTALLS)
    if date_at is None or installs_at is None:
        raise UnknownReportFormat(
            f"В отчёте Google Play нет колонок даты и установок: {header[:12]}"
        )
    package_at = _column(header, _PLAY_PACKAGE)
    deletions_at = _column(header, _PLAY_DELETIONS)
    devices_at = _column(header, _PLAY_DEVICES)

    days: dict[date, dict] = {}
    for cells in rows[1:]:
        if len(cells) <= max(date_at, installs_at):
            continue
        if package_at is not None and len(cells) > package_at:
            if cells[package_at].strip() != settings.GOOGLE_PLAY_PACKAGE_NAME:
                continue
        try:
            day = _day(cells[date_at])
            installs = _number(cells[installs_at])
        except ValueError:
            continue

        # Удаления у Google уже отрицательные; знак снимаем, чтобы колонка
        # значила на обеих платформах одно и то же.
        deletions = None
        if deletions_at is not None and len(cells) > deletions_at:
            try:
                deletions = abs(_number(cells[deletions_at]))
            except ValueError:
                deletions = None
        devices = None
        if devices_at is not None and len(cells) > devices_at:
            try:
                devices = _number(cells[devices_at])
            except ValueError:
                devices = None

        days[day] = {"installs": installs, "deletions": deletions, "devices": devices}
    return days


class StoreInstallsService:
    def __init__(self, repo: StoreInstallsRepository):
        self.repo = repo
        # Неудачи подряд по источнику — для порога ERROR в `sync_once`. В памяти
        # процесса: цикл держит один экземпляр, а перезапуск обнуляет счёт, что
        # лишь отодвигает ERROR на пару часов.
        self._failures: dict[str, int] = {}

    # ------------------------------------------------------------- App Store

    async def _ensure_request(self, state: dict | None, access_type: str) -> str:
        """Id подписки на отчёты. Создаёт её, только если такой ещё нет.

        Порядок «из своей таблицы → из списка Apple → создать» не перестраховка:
        каждый лишний POST заводит в аккаунте ещё одну подписку, и увидеть их
        можно только из этого же API. Своя таблица снимает даже чтение списка.
        """
        if state and state.get("request_id"):
            return state["request_id"]

        app_id = settings.APPSTORE_APP_ID
        existing = await appstore_api.list_report_requests(app_id)
        matching = [
            r
            for r in existing
            if (r.get("attributes") or {}).get("accessType") == access_type
        ]
        if matching:
            return matching[0]["id"]

        created = await appstore_api.create_report_request(app_id, access_type)
        logger.info(
            "App Store: заведена подписка %s на отчёты %s", access_type, created.get("id")
        )
        return created["id"]

    async def _ensure_report(
        self, request_id: str, state: dict | None, name: str
    ) -> str | None:
        """Id нужного отчёта внутри подписки. None — каталог ещё не готов."""
        if state and state.get("report_id"):
            return state["report_id"]

        reports = await appstore_api.list_reports(request_id)
        for report in reports:
            if (report.get("attributes") or {}).get("name") == name:
                return report["id"]
        if reports:
            logger.warning(
                "App Store: в каталоге из %d отчётов нет «%s»", len(reports), name
            )
        return None

    async def _read_instance(self, instance_id: str, parse) -> dict[date, dict]:
        """Все сегменты одного среза, сложенные по суткам."""
        days: dict[date, dict] = {}
        for segment in await appstore_api.list_instance_segments(instance_id):
            url = (segment.get("attributes") or {}).get("url")
            if not url:
                continue
            raw = await appstore_api.download_segment(url)
            try:
                text = gzip.decompress(raw).decode("utf-8")
            except (OSError, EOFError):
                # Не всякий сегмент сжат; Apple отдаёт и голый текст.
                text = raw.decode("utf-8", errors="replace")
            for day, values in parse(text).items():
                bucket = days.setdefault(day, dict.fromkeys(values, 0))
                for key, value in values.items():
                    bucket[key] += value
        return days

    async def _sync_apple_request(
        self,
        source: str,
        access_type: str,
        report_name: str,
        parse,
        *,
        overwrite: bool,
        waiting_error: str,
        limit: int,
    ) -> int:
        """Новые суточные срезы одного отчёта одной подписки → mydb.

        Возвращает число записанных суток. Пишутся только поля, которые
        возвращает `parse`: установки и удаления iOS приезжают из разных
        отчётов в одну строку суток, и запись одного не должна стирать другое.

        `overwrite=False` — заполнять только пустое. Так пишет снапшот: его
        числа посчитаны один раз, а сутки, что есть и у ONGOING, там свежее —
        Apple уточняет день задним числом.
        """
        state = await self.repo.get_state(source)
        request_id = await self._ensure_request(state, access_type)
        await self.repo.save_state(source, request_id=request_id)

        report_id = await self._ensure_report(request_id, state, report_name)
        if report_id is None:
            # Каталог отчётов Apple отдаёт сразу после создания подписки, так
            # что сюда попадают только первые минуты её жизни.
            await self.repo.save_state(source, error="Apple ещё не собрал каталог отчётов")
            return 0
        await self.repo.save_state(source, report_id=report_id)

        instances = await appstore_api.list_report_instances(report_id, "DAILY")
        if not instances:
            # Пусто после прочитанных срезов — не ожидание: снапшот свою историю
            # отдал, а Apple потом убирает его срезы (на проде к 22.10.2026 их не
            # осталось ни одного). «Ещё собирает» тут читалось бы как «истории нет».
            if (state or {}).get("last_instance"):
                await self.repo.save_state(source, synced=True, error=None)
            else:
                await self.repo.save_state(source, error=waiting_error)
            return 0

        done = (state or {}).get("last_instance") or ""
        fresh = sorted(
            (
                i
                for i in instances
                if (i.get("attributes") or {}).get("processingDate", "") > done
            ),
            key=lambda i: (i.get("attributes") or {}).get("processingDate", ""),
        )[:limit]

        written = 0
        for instance in fresh:
            processing_date = (instance.get("attributes") or {}).get(
                "processingDate", ""
            )
            days = await self._read_instance(instance["id"], parse)
            written += await self.repo.upsert_days(
                "ios",
                [
                    {"day": day, **values, "source_ref": f"asc:{processing_date}"}
                    for day, values in days.items()
                ],
                overwrite=overwrite,
            )
            await self.repo.save_state(source, last_instance=processing_date, synced=True)

        await self.repo.save_state(source, synced=True, error=None)
        return written

    async def sync_apple(self) -> int:
        """Свежие сутки: подписка ONGOING, по срезу в день."""
        return await self._sync_apple_request(
            SOURCE_APP_STORE,
            appstore_api.ONGOING,
            APPLE_DOWNLOADS_REPORT,
            parse_apple_downloads,
            overwrite=True,
            waiting_error="Apple ещё готовит первые данные (24-48 часов после подписки)",
            limit=MAX_INSTANCES_PER_RUN,
        )

    async def sync_apple_history(self) -> int:
        """История до ONGOING: разовый снапшот ONE_TIME_SNAPSHOT.

        ONGOING начинает с дня своего создания и назад не смотрит — первый срез
        принёс трое суток, а приложение в магазине давно. Всё, что раньше, Apple
        отдаёт только снапшотом: отдельная подписка, свои срезы, и готовит он их
        дольше, чем ONGOING — несколько суток. Пока он пуст, это не ошибка, а
        ожидание, и строка состояния говорит именно это.
        """
        return await self._sync_apple_request(
            SOURCE_APP_STORE_SNAPSHOT,
            appstore_api.ONE_TIME_SNAPSHOT,
            APPLE_DOWNLOADS_REPORT,
            parse_apple_downloads,
            overwrite=False,
            waiting_error="Apple ещё собирает историю (снапшот готовится несколько суток)",
            limit=MAX_SNAPSHOT_INSTANCES_PER_RUN,
        )

    async def sync_apple_deletions(self) -> int:
        """Удаления, свежие сутки: отчёт установок подписки ONGOING."""
        return await self._sync_apple_request(
            SOURCE_APP_STORE_DELETIONS,
            appstore_api.ONGOING,
            APPLE_DELETIONS_REPORT,
            parse_apple_deletions,
            overwrite=True,
            waiting_error="Apple ещё готовит первые данные (24-48 часов после подписки)",
            limit=MAX_INSTANCES_PER_RUN,
        )

    async def sync_apple_deletions_history(self) -> int:
        """Удаления, история: отчёт установок из снапшота."""
        return await self._sync_apple_request(
            SOURCE_APP_STORE_DELETIONS_SNAPSHOT,
            appstore_api.ONE_TIME_SNAPSHOT,
            APPLE_DELETIONS_REPORT,
            parse_apple_deletions,
            overwrite=False,
            waiting_error="Apple ещё собирает историю (снапшот готовится несколько суток)",
            limit=MAX_SNAPSHOT_INSTANCES_PER_RUN,
        )

    # ----------------------------------------------------------- Google Play

    async def sync_google(self) -> int:
        """Качает текущий и прошлый месяц: числа за свежие сутки уточняются."""
        if not play_reports.is_configured():
            await self.repo.save_state(
                SOURCE_GOOGLE_PLAY,
                error="Не задан бакет отчётов (GOOGLE_PLAY_REPORTS_BUCKET)",
            )
            return 0

        today = datetime.now(UTC).date()
        first_of_month = today.replace(day=1)
        months = [
            (first_of_month - timedelta(days=1)).strftime("%Y%m"),
            today.strftime("%Y%m"),
        ]

        written = 0
        missing: list[str] = []
        for month in months:
            try:
                text = await play_reports.fetch_installs_csv(month)
            except play_reports.PlayReportNotFound:
                # Штатно: отчёт за начавшийся месяц появляется не первого числа.
                missing.append(month)
                continue
            days = parse_play_report(text)
            written += await self.repo.upsert_days(
                "android",
                [
                    {
                        "day": day,
                        "installs": values["installs"],
                        "deletions": values["deletions"],
                        "devices": values["devices"],
                        "source_ref": f"play:{month}",
                    }
                    for day, values in days.items()
                ],
            )

        if len(missing) == len(months):
            await self.repo.save_state(
                SOURCE_GOOGLE_PLAY,
                error=f"В бакете нет отчётов за {', '.join(missing)}",
            )
            return 0

        await self.repo.save_state(SOURCE_GOOGLE_PLAY, synced=True, error=None)
        return written

    # ------------------------------------------------------------------ оба

    async def sync_once(self) -> dict[str, int | str]:
        """Один заход по обоим магазинам.

        Отказ одного не отменяет второго: платформы независимы, и молчание
        Google не повод потерять сутки Apple. Ошибка каждого оседает в его
        строке состояния и уезжает на экран словами.

        **В GlitchTip — только отказ подряд, а не каждый.** Analytics Reports API
        Apple регулярно отвечает таймаутом или 401 на исправный ключ и через час
        снова работает; ERROR на каждый такой заход давал по событию на
        источник (API-3C…3U — ни одного настоящего отказа). Порог
        `ALERT_AFTER_FAILURES` заходов подряд — несколько часов без данных: это
        уже не сбой у Apple, а то, что надо чинить. Ниже порога — WARNING.
        """
        result: dict[str, int | str] = {}
        for source, run in (
            (SOURCE_APP_STORE, self.sync_apple),
            (SOURCE_APP_STORE_SNAPSHOT, self.sync_apple_history),
            (SOURCE_APP_STORE_DELETIONS, self.sync_apple_deletions),
            (SOURCE_APP_STORE_DELETIONS_SNAPSHOT, self.sync_apple_deletions_history),
            (SOURCE_GOOGLE_PLAY, self.sync_google),
        ):
            try:
                result[source] = await run()
                self._failures.pop(source, None)
            except (
                appstore_api.AppStoreApiError,
                appstore_api.AppStoreApiNotConfigured,
                GooglePlayError,
                GooglePlayNotConfigured,
                UnknownReportFormat,
            ) as exc:
                failures = self._failures.get(source, 0) + 1
                self._failures[source] = failures
                if failures >= ALERT_AFTER_FAILURES:
                    logger.error("Тянучка %s не удаётся %s раз подряд: %r", source, failures, exc)
                else:
                    logger.warning("Тянучка %s не удалась (%s-й раз подряд): %r", source, failures, exc)
                await self.repo.save_state(source, error=str(exc))
                result[source] = f"ошибка: {exc}"
        return result
