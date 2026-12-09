from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from catalog_importer.importers.apphome_commerceml import APPHOME_COMMERCE_ML_SLUG
from catalog_importer.importers.registry import UnknownImporterError, get_import_parser
from catalog_importer.queue.stream import enqueue_import
from catalog_importer.services import (
    category_mappings,
    company_settings,
    feed_sources,
    transistor_auth,
)
from catalog_importer.services import jobs as job_repo
from catalog_importer.services.feed_fetcher import (
    FeedFetchFailed,
    FeedFetchRetriable,
    fetch_feed,
)
from catalog_importer.services.feed_url import TILDA_FAMILY_SLUGS, companion_url
from catalog_importer.services.google_drive import (
    GoogleDriveError,
    GoogleDriveLimits,
    GoogleDriveRetriable,
)
from catalog_importer.services.tilda_fetcher import fetch_tilda_feed
from catalog_importer.workers import advisory_lock

log = logging.getLogger("catalog_importer.scheduler")

_SCHEDULER_LOCK_KEY = "yml_scheduler"

# Через сколько повторять временную ошибку скачивания: следующий тик, пять
# минут, четверть часа, час. Первую прощаем тиком — сеть моргнула, и ждать
# ради этого пять минут незачем; вторая и третья одинаковые ошибки подряд это
# уже не рябь, а состояние, и долбить его тиком бессмысленно. Дальше ступеней
# нет: повторяем со штатным интервалом источника. Спрашивать чаще, чем этот
# фид вообще имеет смысл спрашивать, не нужно и в беде.
_RETRY_DELAYS = (
    timedelta(0),
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(hours=1),
)


def _now() -> datetime:
    return datetime.now(UTC)


def _feed_filename(url: str, suffix: str = ".yml") -> str:
    """Отображаемое имя файла фида. У API-ссылок (Tilda) в пути нет ни имени,
    ни расширения — дополняем, чтобы в истории импортов не висело «getproductslist»."""
    name = Path(urlparse(url).path).name
    if not name:
        return f"feed{suffix}"
    if not Path(name).suffix:
        return f"{name}{suffix}"
    return name


def _download_suffix(importer_slug: str) -> str:
    """Расширение файла фида берём у парсера — он же его потом и проверяет."""
    try:
        return get_import_parser(importer_slug).download_suffix
    except UnknownImporterError:
        # Неизвестный slug — задача всё равно упадёт на разборе, но с внятной
        # ошибкой парсера, а не на догадке о расширении здесь.
        return ".yml"


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _remove_artifact(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        _unlink(path)


async def _mark_unchanged(deps, source: dict, fingerprint: str) -> None:
    await category_mappings.touch_company_pending(
        deps.pool, source["company_id"], seen_at=_now()
    )
    await feed_sources.mark_synced(
        deps.pool,
        source["id"],
        status="skipped_unchanged",
        feed_hash=fingerprint,
        interval_hours=source["interval_hours"],
    )


async def _fetch_drive_snapshot(deps, source: dict, destination: Path):
    client = getattr(deps, "google_drive_client", None)
    if client is None:
        raise GoogleDriveError("Google Drive API key не настроен")
    limits = getattr(deps, "google_drive_limits", None) or GoogleDriveLimits()
    manifest = await client.build_manifest(source["url"], limits=limits)
    if manifest.fingerprint == source.get("last_feed_hash"):
        return manifest, None
    await client.download_snapshot(
        source["url"],
        dest_dir=destination,
        limits=limits,
        expected_manifest=manifest,
        include_suffixes=frozenset({".xml"}),
    )
    return manifest, destination / "drive-manifest.json"


def _retry_delay(source: dict, interval_hours: int) -> timedelta:
    """Через сколько повторить временную ошибку.

    Считаем по числу неудач ПОДРЯД: любая удачная синхронизация обнуляет его
    (`mark_synced`), поэтому ступень означает «столько раз подряд не вышло», а
    не «столько раз не выходило когда-либо».

    Ступень длиннее интервала получиться не может: последняя из них — час, а
    интервалов короче часа не бывает (`CHECK (interval_hours >= 1)`).
    """
    attempt = int(source.get("consecutive_failures") or 0)
    if attempt >= len(_RETRY_DELAYS):
        return timedelta(hours=interval_hours)
    return _RETRY_DELAYS[attempt]


async def tick_feed_source(deps, source: dict, *, force: bool = False) -> None:
    """Обрабатывает один созревший источник: качает фид, по хэшу решает —
    пропустить неизменённый или поставить validate-задачу с авто-apply.

    `force=True` — ручной синк с кнопки: пропуск по неизменённому хэшу
    отключается. Иначе кнопка «Синхронизировать сейчас» после починки маппинга
    категорий или парсера молча ничего не делала бы — фид тот же, хэш совпал.
    """
    feed_source_id = source["id"]
    interval_hours = source["interval_hours"]
    importer_slug = source["importer_slug"]
    sync_requested_at = source.get("sync_requested_at")

    async def clear_manual_request() -> None:
        if sync_requested_at is not None:
            await feed_sources.clear_sync_request(
                deps.pool, feed_source_id, sync_requested_at
            )

    if importer_slug == APPHOME_COMMERCE_ML_SLUG:
        allowed = await company_settings.has_importer_access(
            deps.pool,
            company_id=source["company_id"],
            importer_slug=importer_slug,
        )
        if not allowed:
            await feed_sources.mark_synced(
                deps.pool,
                feed_source_id,
                status="failed",
                error="доступ к персональному парсеру AppHome CommerceML отключён",
                interval_hours=interval_hours,
            )
            await clear_manual_request()
            return

    # 1. Двигаем next_sync_at вперёд СРАЗУ — защита от повторного захвата
    #    параллельным тиком/репликой, пока идёт скачивание.
    await feed_sources.set_next_sync_at(
        deps.pool, feed_source_id, _now() + timedelta(hours=interval_hours)
    )
    # Видимый шаг «получаем товары»: задачи ещё нет, и без этого статуса
    # скачивание не отличалось на карточке от «ничего не происходит».
    await feed_sources.mark_downloading(deps.pool, feed_source_id)

    job_id = uuid.uuid4()
    suffix = _download_suffix(importer_slug)
    is_drive = importer_slug == APPHOME_COMMERCE_ML_SLUG
    companions = _companion_files(importer_slug)
    # Формат из нескольких файлов кладётся в папку задачи — как снимок Drive.
    # Справочники обязаны лежать РЯДОМ с товарами: воркер разбирает файл уже
    # без сети, и в общей папке загрузок соседний импорт затёр бы `groups.xml`.
    dest = deps.upload_dir / (
        str(job_id) if (is_drive or companions) else f"{job_id}{suffix}"
    )

    # Tilda отдаёт каталог срезами (slice/size) — её качает отдельный фетчер,
    # склеивающий все срезы; остальные фиды приходят одним файлом.
    try:
        if is_drive:
            manifest, manifest_path = await _fetch_drive_snapshot(deps, source, dest)
            if manifest_path is None and not force:
                await _mark_unchanged(deps, source, manifest.fingerprint)
                return
            if manifest_path is None:
                # force-синк неизменённой папки всё равно требует локальный XML-снимок.
                await deps.google_drive_client.download_snapshot(
                    source["url"],
                    dest_dir=dest,
                    limits=getattr(deps, "google_drive_limits", None)
                    or GoogleDriveLimits(),
                    expected_manifest=manifest,
                    include_suffixes=frozenset({".xml"}),
                )
                manifest_path = dest / "drive-manifest.json"
            result_path = manifest_path
            fingerprint = manifest.fingerprint
            source_filename = "drive-manifest.json"
        elif companions:
            cookie = await _session_cookie(deps, source["url"])
            result_path, fingerprint = await _fetch_with_companions(
                deps, source["url"], companions, dest, suffix, cookie=cookie
            )
            source_filename = _feed_filename(source["url"], suffix)
        else:
            fetch = fetch_tilda_feed if importer_slug in TILDA_FAMILY_SLUGS else fetch_feed
            result = await fetch(
                source["url"],
                dest_path=dest,
                max_mb=deps.feed_max_mb,
                timeout_s=deps.feed_fetch_timeout_s,
            )
            result_path = result.path
            fingerprint = result.sha256
            source_filename = _feed_filename(source["url"], suffix)
    except (
        FeedFetchRetriable,
        GoogleDriveRetriable,
        transistor_auth.TransistorAuthRetriable,
    ) as exc:
        # Временная ошибка: сеть моргнула, лежит сервер поставщика, не ответил
        # DNS. Повторяем, но с отступом и со следом в источнике: без следа
        # компания видит «Ещё не обновлялось» и не знает, что мы уже сутки
        # стучимся в её ссылку, а без отступа опечатка в домене стучится тиком
        # вечно — 1200 попыток в сутки и столько же строк в логе.
        log.warning("фид %s: временная ошибка скачивания: %s", feed_source_id, exc)
        _remove_artifact(dest)
        await feed_sources.mark_retry(
            deps.pool,
            feed_source_id,
            error=str(exc),
            retry_in=_retry_delay(source, interval_hours),
        )
        # Нажатие «Синхронизировать сейчас» считаем отвеченным. `due_for_sync`
        # берёт источник с непогашенной просьбой независимо от `next_sync_at`,
        # и оставленная отметка отменяла бы весь отступ: одно нажатие — повтор
        # каждый тик до скончания века. Ответ у нас есть, он в карточке.
        await clear_manual_request()
        return
    except (
        FeedFetchFailed,
        GoogleDriveError,
        transistor_auth.TransistorAuthFailed,
    ) as exc:
        # Постоянная ошибка (4xx/слишком большой/заблокирован): failed, не долбим
        # битый URL — next_sync_at сдвинут на интервал внутри mark_synced.
        # Отказ дилерского входа сюда же: мимо этих веток он доходил до общего
        # except в цикле, и источник висел в `queued` без задачи и без текста.
        log.warning("фид %s: ошибка скачивания: %s", feed_source_id, exc)
        _remove_artifact(dest)
        await feed_sources.mark_synced(
            deps.pool,
            feed_source_id,
            status="failed",
            error=str(exc),
            interval_hours=interval_hours,
        )
        await clear_manual_request()
        return

    # 2. Неизменённый фид — задачу не плодим (кроме ручного force-синка).
    if not force and fingerprint == source.get("last_feed_hash"):
        _remove_artifact(dest)
        # Задача не создаётся → upsert_pending не выполнится → last_seen_at у
        # несопоставленных путей замрёт. У компании со стабильным каталогом это
        # норма, и вычистка по порогу снесла бы весь список сопоставления, а
        # обратно пути не пришли бы: фид-то не меняется. Отмечаем их живыми.
        await _mark_unchanged(deps, source, fingerprint)
        return

    # 3. Фид изменился — validate-задача с авто-apply.
    await job_repo.insert_job(
        deps.pool,
        job_id=job_id,
        company_id=source["company_id"],
        phase="validate",
        importer_slug=importer_slug,
        file_path=str(result_path),
        source_filename=source_filename,
        delete_missing=source["delete_missing"],
        feed_source_id=feed_source_id,
        auto_apply=True,
    )
    await enqueue_import(
        deps.redis,
        stream=deps.stream_name,
        job_id=str(job_id),
        phase="validate",
        company_id=source["company_id"],
    )
    await feed_sources.mark_synced(
        deps.pool,
        feed_source_id,
        status="running",
        feed_hash=fingerprint,
        job_id=job_id,
        interval_hours=interval_hours,
    )
    await clear_manual_request()


async def _process_due_sources(deps) -> None:
    sources = await feed_sources.due_for_sync(deps.pool)
    for source in sources:
        try:
            await tick_feed_source(
                deps,
                source,
                force=source.get("sync_requested_at") is not None,
            )
        except Exception:  # noqa: BLE001 — один битый источник не валит цикл
            log.exception("планировщик: ошибка источника %s", source.get("id"))
            await _fail_after_crash(deps, source)


async def _fail_after_crash(deps, source: dict) -> None:
    """Непредвиденное падение источника — `failed`, а не вечное «идёт».

    Штатные ветки `tick_feed_source` сами пишут итог. Сюда доходит то, о чём
    они не знают, и источник оставался бы в `downloading`/`queued`: карточка
    бесконечно показывала бы «Получаем товары», а непогашенная ручная просьба
    гнала бы скачивание каждый тик.
    """
    try:
        await feed_sources.mark_synced(
            deps.pool,
            source["id"],
            status="failed",
            error="синхронизация прервалась из-за внутренней ошибки",
            interval_hours=source["interval_hours"],
        )
        if source.get("sync_requested_at") is not None:
            await feed_sources.clear_sync_request(
                deps.pool, source["id"], source["sync_requested_at"]
            )
    except Exception:  # noqa: BLE001 — не валим цикл второй раз
        log.exception("планировщик: не удалось отметить сбой источника %s", source.get("id"))


async def _sleep_until_shutdown(shutdown_event: asyncio.Event, timeout: float) -> None:
    try:
        await asyncio.wait_for(shutdown_event.wait(), timeout=timeout)
    except TimeoutError:
        pass


async def run_scheduler(deps, shutdown_event: asyncio.Event) -> None:
    """Цикл планировщика с лидер-локом: только одна реплика обрабатывает фиды.

    Лок — сессионный pg_try_advisory_lock на выделенном соединении, удерживается
    между тиками; при падении лидера лок освобождается и его подхватит другая
    реплика (она повторяет попытку каждый тик)."""
    log.info("планировщик запущен (tick=%ss)", deps.scheduler_tick_s)
    async with deps.pool.acquire() as conn:
        have_lock = False
        try:
            while not shutdown_event.is_set():
                if not have_lock:
                    have_lock = await advisory_lock.try_session_advisory_lock(
                        conn, _SCHEDULER_LOCK_KEY
                    )
                    if have_lock:
                        log.info("планировщик: получен лидер-лок")
                        requeued = await feed_sources.requeue_interrupted_downloads(deps.pool)
                        if requeued:
                            log.info(
                                "планировщик: %d прерванных скачиваний снова в очереди",
                                requeued,
                            )
                if have_lock:
                    await _process_due_sources(deps)
                await _sleep_until_shutdown(shutdown_event, deps.scheduler_tick_s)
        finally:
            if have_lock:
                await advisory_lock.session_advisory_unlock(conn, _SCHEDULER_LOCK_KEY)
    log.info("планировщик остановлен")


def _companion_files(importer_slug: str) -> tuple[str, ...]:
    try:
        return get_import_parser(importer_slug).companion_files
    except UnknownImporterError:
        # Неизвестный слаг разберётся дальше по общему пути; здесь молчим,
        # чтобы не подменять его ошибку своей.
        return ()


async def _session_cookie(deps, url: str) -> str | None:
    """Куки для выгрузок за авторизацией; для чужих ссылок — None."""
    return await transistor_auth.cookie_for_url(
        deps.redis,
        url,
        login=getattr(deps, "transistor_login", ""),
        password=getattr(deps, "transistor_password", ""),
    )


async def _fetch_with_companions(
    deps,
    url: str,
    companions: tuple[str, ...],
    dest: Path,
    suffix: str,
    *,
    cookie: str | None,
) -> tuple[Path, str]:
    """Скачать выгрузку вместе со справочниками и посчитать общий отпечаток.

    Отпечаток — по ВСЕМ файлам: переименование группы у поставщика не трогает
    файл товаров, но меняет пути категорий, то есть раскладку товаров по
    каталогу. По отпечатку одного файла такой синк был бы пропущен как
    «ничего не изменилось».
    """
    dest.mkdir(parents=True, exist_ok=True)
    main_path = dest / f"products{suffix}"
    result = await fetch_feed(
        url,
        dest_path=main_path,
        max_mb=deps.feed_max_mb,
        timeout_s=deps.feed_fetch_timeout_s,
        cookie=cookie,
    )
    parts = [result.sha256]
    for name in companions:
        companion = await fetch_feed(
            companion_url(url, name),
            dest_path=dest / name,
            max_mb=deps.feed_max_mb,
            timeout_s=deps.feed_fetch_timeout_s,
            cookie=cookie,
        )
        parts.append(f"{name}:{companion.sha256}")
    return result.path, hashlib.sha256("|".join(parts).encode()).hexdigest()
