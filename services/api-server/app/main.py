import asyncio
import os
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api_versions import build_v1, build_web
from app.clients.vk_oauth import VKIDClient
from app.clients.yandex_oauth import YandexIDClient
from app.config import settings as app_settings
from app.database import connect_db
from app.exceptions import ForbiddenError, NotFoundError
from app.openapi_mobile import register_mobile_openapi
from app.redis import create_redis_pool
from app.routers import admin_content_analytics as admin_content_analytics_router
from app.routers import admin_feed_preview as admin_feed_preview_router
from app.routers import app_installs as app_installs_router
from app.routers import appstore_connect as appstore_connect_router
from app.routers import attribute_normalization as attribute_normalization_router
from app.routers import imports as imports_router
from app.routers import internal as internal_router
from app.routers import internal_room_mcp
from app.routers import search_hints as search_hints_router
from app.routers import store_installs as store_installs_router
from app.services import app_activity
from app.utils import request_context
from app.utils.admin_auth import AdminUserDep
from app.utils.logging import get_logger
from app.utils.rate_limit import limiter, rate_limit_exceeded_handler

# Получаем логгер
logger = get_logger("main")

if app_settings.SENTRY_DSN:
    import logging

    from sentry_sdk.integrations.asyncpg import AsyncPGIntegration
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.grpc import GRPCIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    from app.utils.sentry_scrubber import build_event_scrubber
    from app.utils.sentry_tracing import make_traces_sampler, propagation_targets
    sentry_sdk.init(
        dsn=app_settings.SENTRY_DSN,
        # Без release GlitchTip не знает, в каком выкате появилась ошибка, и не
        # может сказать «вернулась после исправления».
        release=app_settings.SENTRY_RELEASE or None,
        # По умолчанию SDK пишет «production» при любом ENV, и локальный запуск
        # с DSN дев-стенда выглядел бы как прод.
        environment="production" if app_settings.is_prod else app_settings.ENV.strip().lower(),
        integrations=[
            FastApiIntegration(),
            AsyncPGIntegration(),
            # Отрезок на вызов visual-search и sentry-trace в его метаданных —
            # сервис продолжает трассу (NEC-589). Канал создаётся в lifespan,
            # то есть после init: интеграция перехватывает его конструктор.
            GRPCIntegration(),
            LoggingIntegration(
                level=logging.WARNING,     # WARNING и выше — как breadcrumbs
                event_level=logging.ERROR, # ERROR и выше — как отдельные события
            ),
        ],
        traces_sampler=make_traces_sampler(
            app_settings.SENTRY_TRACES_SAMPLE_RATE, app_settings.SENTRY_TRACES_HOT_RATE,
        ),
        trace_propagation_targets=propagation_targets([
            app_settings.SYNCDB_URL,
            app_settings.ANALYTICS_BASE_URL,
            f"{app_settings.TYPESENSE_PROTOCOL}://{app_settings.TYPESENSE_HOST}:{app_settings.TYPESENSE_PORT}",
            app_settings.CAP_INTERNAL_URL,
        ]),
        send_default_pii=False,
        # Умолчаний скраббера не хватает: заголовки межсервисной авторизации
        # лежат внутри локальных переменных кадра, а туда он по умолчанию не
        # заходит. Разбор причин — в самом модуле.
        event_scrubber=build_event_scrubber(),
    )


async def _session_cleanup_loop(pool) -> None:
    """Раз в сутки удаляет истёкшие и отозванные сессии из БД."""
    from app.repositories.sessions import SessionRepository
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            deleted = await SessionRepository(pool).cleanup_expired()
            if deleted:
                logger.info(f"🧹 Сессии: удалено {deleted} истёкших записей")
        except Exception as e:
            logger.warning(f"⚠️ Ошибка при очистке сессий: {e}")


async def _filter_layer_nightly_loop(pool) -> None:
    """Раз в сутки — пересчёт слоя фильтров всего каталога (NEC-634).

    Страховка: обычно слой пересчитывается после импорта компании, сохранения
    товара и решения в словаре. Пишет только разницу. Первый проход — через
    час после старта, чтобы не совпадать с прогревом после выкатки.
    """
    from app.services.filter_layer.recompute import FilterLayerService
    await asyncio.sleep(3600)
    while True:
        try:
            results = await FilterLayerService(pool).recompute_all(apply=True)
            changed = sum(r.changed for r in results)
            logger.info(f"🧮 Слой фильтров: компаний {len(results)}, изменено товаров {changed}")
        except Exception as e:
            logger.warning(f"⚠️ Ошибка пересчёта слоя фильтров: {e}")
        await asyncio.sleep(24 * 3600)


async def _activity_retention_loop(pool) -> None:
    """Раз в сутки чистит журнал действий старше ACTIVITY_RETENTION_DAYS.

    Единственная таблица схемы, растущая без тормоза: журнал append-only и
    пополняется каждым действием в кабинете и в админке. 0 в настройке —
    не чистить вовсе.
    """
    from app.repositories.activity_log import ActivityLogRepository
    while True:
        await asyncio.sleep(24 * 3600)
        days = app_settings.ACTIVITY_RETENTION_DAYS
        if days <= 0:
            continue
        try:
            removed = await ActivityLogRepository(pool).delete_older_than(days)
            if removed:
                logger.info(f"🧹 Журнал действий: удалено {removed} событий старше {days} дней")
        except Exception as e:
            logger.warning(f"⚠️ Ошибка при очистке журнала действий: {e}")


async def _account_cleanup_loop(pool, redis=None) -> None:
    """Окончательное удаление аккаунтов кабинета с истёкшим грейс-периодом.

    Первый проход — сразу после старта, дальше по интервалу. Со «сначала спать
    сутки» джоб не выполнялся вовсе: раскатка чаще раза в день отменяла задачу
    до её первого пробуждения, и аккаунты с истёкшим грейсом копились годами.

    Логика — в app/services/account_purge.py; здесь только расписание.
    """
    from app.services.account_purge import AccountPurgeService
    service = AccountPurgeService(pool, redis)
    interval = app_settings.ACCOUNT_PURGE_INTERVAL_SECONDS
    first = True
    while True:
        if not first:
            await asyncio.sleep(interval)
        first = False
        try:
            stats = await service.purge_expired()
            if any(stats.values()):
                logger.info(
                    f"🧹 Аккаунты с истёкшим грейсом: удалено {stats['deleted']}, "
                    f"обезличено {stats['anonymized']}, ошибок {stats['failed']}"
                )
        except Exception as e:
            logger.warning(f"⚠️ Ошибка при очистке удалённых аккаунтов: {e}")


async def _customer_account_anonymize_loop(pool) -> None:
    """Раз в сутки обезличивает customer-аккаунты с истёкшим 30-дневным грейсом.

    Реального DELETE нет — на customer.oauth_accounts висят FK ON DELETE RESTRICT
    из orders/payments. Джоб чистит перс. данные и токены, а provider_user_id
    заменяет тумбстоуном, освобождая натуральный ключ. Сами сессии отзываются
    ещё в момент удаления, отдельно чистить их здесь не нужно.
    """
    from app.repositories.oauth_identities import OAuthIdentityRepository
    repo = OAuthIdentityRepository(pool)
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            ids = await repo.anonymize_expired(30)
            for account_id in ids:
                logger.info(f"🕵️ Обезличен customer-аккаунт {account_id} (истёк 30-дневный грейс)")
        except Exception as e:
            logger.warning(f"⚠️ Ошибка при обезличивании customer-аккаунтов: {e}")


async def _photo_generation_reaper_loop(pool, booted_at: datetime) -> None:
    """Разбирает генерации, зависшие в 'processing' после рестарта api-server.

    Генерация запускается через FastAPI BackgroundTasks внутри процесса
    api-server и при рестарте обрывается: job навсегда остаётся 'processing',
    а зарезервированные средства — заблокированными. Reaper пытается дозабрать
    результат у GPTunnel по сохранённому task_id (хранится 48ч) и довести job
    до 'completed'; если нельзя — возвращает резерв. Первый прогон — сразу после
    старта, далее по интервалу. Первый прогон берёт всё, что начато до
    ``booted_at``, без порога зависания: иначе генерация, прерванная деплоем,
    ждала бы его 15 минут.
    """
    from app.repositories.photo_generation import PhotoGenerationRepository
    from app.services.photo_generation import PhotoGenerationService
    service = PhotoGenerationService(PhotoGenerationRepository(pool))
    interval = app_settings.PHOTO_GENERATION_REAPER_INTERVAL_SECONDS
    first = True
    while True:
        if not first:
            await asyncio.sleep(interval)
        try:
            result = await service.reap_stuck_jobs(
                orphaned_before=booted_at if first else None
            )
            if result["recovered"] or result["failed"] or result["adopted"]:
                logger.info(
                    f"♻️ Photo-gen reaper: восстановлено {result['recovered']}, "
                    f"подхвачено {result['adopted']}, "
                    f"провалено {result['failed']}, отложено {len(result['skipped'])}"
                )
        except Exception as e:
            logger.warning(f"⚠️ Ошибка photo-gen reaper: {e}")
        first = False


async def _procurement_categorizer_loop(pool, events=None) -> None:
    """Подхватывает позиции проектов комплектации, оставшиеся без категории от нейросети.

    Первый проход сразу при старте: перезапуск мог оборвать фоновые задачи.
    После категоризации уходит рассылка поставщикам.
    """
    from app.services.procurement_categorizer import RequestCategorizer
    from app.services.procurement_notifications import build_notifier
    notifier = build_notifier(pool, events)
    categorizer = RequestCategorizer(
        pool, on_categorized=notifier.notify_new_request, on_failed=notifier.notify_category_failed
    )
    while True:
        try:
            count = await categorizer.catch_up()
            if count:
                logger.info(f"Комплектация: обработано позиций и рассылок: {count}")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"⚠️ Ошибка цикла категоризации заявок: {e}")
        await asyncio.sleep(app_settings.PROCUREMENT_CATEGORIZER_INTERVAL_SECONDS)


async def _procurement_file_reaper_loop(pool) -> None:
    """Снимает PDF проектов комплектации, застрявшие в 'pending' (клиент не дошёл до confirm)."""
    from app.repositories.procurement import ProcurementRepository
    from app.services.procurement_files import ProcurementFilesService
    service = ProcurementFilesService(pool, ProcurementRepository(pool), None)
    while True:
        await asyncio.sleep(app_settings.VIDEO_POST_REAPER_INTERVAL_SECONDS)
        try:
            count = await service.reap_pending()
            if count:
                logger.info(f"Комплектация: снято брошенных файлов: {count}")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"⚠️ Ошибка цикла снятия pending-файлов комплектации: {e}")


async def _video_post_pending_reaper_loop(pool) -> None:
    """Удаляет видео-посты, застрявшие в 'pending_upload', вместе с их файлами.

    Запись создаётся до загрузки файла (клиент грузит в S3 напрямую по
    presigned-ссылке), поэтому брошенная на полпути загрузка оставляет строку
    навсегда. Ссылка живёт 15 минут — всё, что висит дольше TTL, уже не подтвердится.

    Файл удаляем ПЕРЕД строкой: клиент мог залить объект и не дойти до confirm,
    и тогда в бакете остаётся мусор. Если снести строку первой, а удаление в S3
    упадёт, ссылку на объект мы уже потеряем — со следующего прохода его никто
    не найдёт. При обратном порядке упавшее удаление просто повторится позже
    (отсутствующий объект для delete_file не ошибка).
    """
    from app.clients.s3 import delete_file
    from app.repositories.video_posts import VideoPostRepository
    repo = VideoPostRepository(pool)
    while True:
        await asyncio.sleep(app_settings.VIDEO_POST_REAPER_INTERVAL_SECONDS)
        try:
            stale = await repo.list_stale_pending_uploads(
                app_settings.VIDEO_POST_PENDING_TTL_SECONDS
            )
            if not stale:
                continue
            purged: list[int] = []
            for row in stale:
                source_url = row.get("source_url")
                if source_url and not await delete_file(source_url):
                    # Объект есть, но снести не вышло — не трогаем строку,
                    # чтобы попробовать ещё раз на следующем проходе.
                    continue
                purged.append(row["id"])
            deleted = await repo.delete_pending_uploads(purged)
            if deleted:
                logger.info(f"🧹 Удалено {deleted} незавершённых загрузок видео")
        except Exception as e:
            logger.warning(f"⚠️ Ошибка при уборке pending_upload видео: {e}")


#: Неудач опроса Play подряд до ERROR и push: три получасовых захода.
PLAY_POLL_ALERT_AFTER_FAILURES = 3


async def _play_version_poll_loop(pool) -> None:
    """Спрашивает Google Play, не раскатана ли новая версия Android.

    Вебхука о выпуске у Play нет (в отличие от App Store Connect), поэтому
    единственный способ узнать о релизе — опрос. Интервал получасовой: номер
    версии нужен не в секунду выхода, а к тому моменту, когда пользователь
    откроет приложение.

    Цикл не падает никогда: любая ошибка — строка в лог и следующий заход.

    **Одна неудача — WARNING, несколько подряд — ERROR и push.** Play то и дело
    отвечает 503 на заход и через полчаса снова работает; ERROR на каждый такой
    раз давал по событию в GlitchTip и ночной push о том, что уже прошло
    (API-3F, 3G, 3K, 3L). Порог `PLAY_POLL_ALERT_AFTER_FAILURES` подряд —
    полтора часа без ответа, а сломанный ключ отказывает на каждом заходе и
    доходит до него сам. Push по-прежнему не чаще раза в сутки — иначе
    сломанный ключ давал бы 48 уведомлений в день.
    """
    from app.clients.google_play import GooglePlayError, GooglePlayNotConfigured
    from app.clients.ntfy import notify
    from app.repositories.app_versions import AppVersionRepository
    from app.services.app_versions import AppVersionService
    from app.services.play_versions import PlayVersionService

    service = PlayVersionService(AppVersionService(AppVersionRepository(pool)))
    alerted_at = 0.0
    failures = 0
    while True:
        await asyncio.sleep(app_settings.PLAY_VERSION_POLL_INTERVAL_SECONDS)
        try:
            await service.sync_once()
            failures = 0
        except (GooglePlayError, GooglePlayNotConfigured) as e:
            failures += 1
            if failures < PLAY_POLL_ALERT_AFTER_FAILURES:
                logger.warning(f"Опрос Google Play не удался ({failures}-й раз подряд): {e}")
                continue
            logger.error(f"Опрос Google Play не удаётся {failures} раз подряд: {e}")
            now = time.monotonic()
            if now - alerted_at >= 86400:
                alerted_at = now
                notify(
                    "Google Play: опрос версии не работает",
                    f"{e}\nПока так, latest_version для Android не обновляется.",
                    tags="rotating_light",
                    priority="high",
                )
        except Exception as e:
            logger.error(f"Опрос Google Play упал неожиданно: {e}", exc_info=True)


async def _yandex_cloud_balance_loop(redis) -> None:
    """Сторожит баланс Yandex Cloud и шлёт push, когда денег осталось мало.

    Первый заход — сразу на старте, а не через час: сервис перезапускается
    чаще, чем раз в интервал, и цикл со сном в начале мог бы не дойти до
    проверки вовсе (та же история, что у чистки удалённых аккаунтов). Лишних
    push'ей это не даёт — память о сказанном лежит в Redis и переживает
    перезапуск, см. `services/yandex_cloud_balance.py`.
    """
    from app.services import yandex_cloud_balance

    while True:
        try:
            await yandex_cloud_balance.check_once(redis)
        except Exception as e:
            logger.error(f"Проверка баланса Yandex Cloud упала неожиданно: {e}", exc_info=True)
        await asyncio.sleep(app_settings.YANDEX_CLOUD_BALANCE_WATCH_INTERVAL_SECONDS)


async def _gptunnel_health_loop(pool) -> None:
    """Раз в минуту проверяет, отвечает ли GPTunnel, и ведёт журнал сбоев.

    Первый заход сразу на старте: до него админка показывает «неизвестно».
    Цикл не падает никогда: отказ провайдера разбирает сервис, сюда доходит
    только неожиданное (например, недоступная база журнала).
    """
    from app.repositories.gptunnel_incidents import GptunnelIncidentsRepository
    from app.services import gptunnel_health

    repo = GptunnelIncidentsRepository(pool)
    while True:
        try:
            await gptunnel_health.check_once(repo)
        except Exception as e:
            logger.error(f"Проверка связи с GPTunnel упала неожиданно: {e}", exc_info=True)
        await asyncio.sleep(app_settings.GPTUNNEL_HEALTH_INTERVAL_SECONDS)


async def _email_bounce_poll_loop(pool) -> None:
    """Разбирает письма-отказы (DSN) из ящика отправителя: какие письма не дошли и кому.

    Первый заход на старте. Сбой (ящик недоступен, не тот пароль) — WARNING, а не ERROR:
    он повторяется каждые пять минут, и ERROR сжёг бы квоту GlitchTip одной причиной.
    """
    from app.services import email_bounces

    while True:
        try:
            await email_bounces.poll_once(pool)
        except Exception as e:
            logger.warning(f"Разбор писем-отказов не удался: {type(e).__name__}: {e}")
        await asyncio.sleep(app_settings.BOUNCE_POLL_INTERVAL_SECONDS)


async def _store_installs_sync_loop(pool) -> None:
    """Тянет установки из App Store и Google Play в mydb.

    Опрос, а не ожидание: оба магазина отдают файлы и никого о них не
    уведомляют. Интервал часовой, хотя новые данные появляются раз в сутки —
    лишние заходы дёшевы (у Apple это один GET списка срезов), а первый запуск
    догоняет историю порциями, по MAX_INSTANCES_PER_RUN срезов за заход.

    **Подписка на отчёты Apple тут не создаётся заново.** Её id лежит в
    mydb.app_store_report_state, и сервис сверяется с ним прежде, чем что-то
    отправлять: каждый лишний POST завёл бы в аккаунте Apple ещё одну.

    Цикл не падает никогда: разбор ошибок по источникам живёт в сервисе, сюда
    доходит только неожиданное.
    """
    from app.repositories.store_installs import StoreInstallsRepository
    from app.services.store_installs import StoreInstallsService

    service = StoreInstallsService(StoreInstallsRepository(pool))
    while True:
        await asyncio.sleep(app_settings.STORE_INSTALLS_SYNC_INTERVAL_SECONDS)
        try:
            result = await service.sync_once()
            logger.info(f"Установки из магазинов: {result}")
        except Exception as e:
            logger.error(f"Тянучка установок упала неожиданно: {e}", exc_info=True)


async def _video_post_transcode_reaper_loop(pool) -> None:
    """Разбирает видео-посты, зависшие в 'processing'/'queued'.

    Закрывает два независимых сценария (см. CLAUDE.md, "## Video posts"):
    воркер умер посреди транскода (heartbeat давно не приходил) — задача
    навсегда осталась бы в 'processing'; либо job потерялся между confirm и
    стримом (Redis лёг в окно xadd) — запись навсегда осталась бы в 'queued'.
    Отдельный от `_video_post_pending_reaper_loop` цикл: у него другой интервал
    (минута, а не час) и другая задача — тот чистит брошенные pending_upload,
    этот возвращает в работу или проваливает уже поставленные транскоды.
    """
    from app.clients.ntfy import notify
    from app.repositories.video_posts import VideoPostRepository
    from app.typesense.sync import fetch_and_upsert_video_post, schedule
    from app.video_enqueue import enqueue_transcode_job
    repo = VideoPostRepository(pool)
    while True:
        await asyncio.sleep(app_settings.VIDEO_POST_TRANSCODE_REAPER_INTERVAL_SECONDS)
        try:
            stale = await repo.list_stale_transcodes(
                app_settings.VIDEO_POST_HEARTBEAT_TIMEOUT_SECONDS,
                app_settings.VIDEO_POST_QUEUED_TIMEOUT_SECONDS,
            )
            if not stale:
                continue
            requeued = 0
            failed = 0
            for row in stale:
                video_post_id = row["id"]
                attempts = row["transcode_attempts"]
                if attempts >= app_settings.VIDEO_POST_MAX_TRANSCODE_ATTEMPTS:
                    # Тот же WHERE status, что и в requeue_transcode: реап лишь
                    # ПРЕДПОЛАГАЕТ смерть воркера по протухшему heartbeat, и
                    # ошибиться может (пауза GC, моргнула сеть). Если воркер
                    # успел сдать complete — не превращаем готовое видео в failed.
                    if await repo.fail_stale_transcode(
                        video_post_id,
                        row["status"],
                        f"Транскодирование не удалось после {attempts} попыток",
                    ) is None:
                        continue
                    failed += 1
                    # Статус сменился помимо воркера — кабинет автора читает
                    # его из Typesense, так что индекс обновляем и здесь.
                    schedule(fetch_and_upsert_video_post(pool, video_post_id))
                    notify(
                        "Видео-пост: транскодирование провалено",
                        f"video_post_id={video_post_id}\n"
                        f"Попыток: {attempts}\n"
                        f"Статус до реапа: {row['status']}",
                        tags="warning",
                    )
                    continue
                # Проверка статуса внутри requeue_transcode закрывает гонку:
                # воркер мог отчитаться complete/fail ровно между выборкой и
                # этим апдейтом — тогда requeue_transcode вернёт None и мы
                # просто пропустим запись, не перетирая результат воркера.
                requeued_row = await repo.requeue_transcode(video_post_id, row["status"])
                if requeued_row is None:
                    continue
                await enqueue_transcode_job(video_post_id, row["source_url"])
                schedule(fetch_and_upsert_video_post(pool, video_post_id))
                requeued += 1
            if requeued or failed:
                logger.info(
                    f"♻️ Video-post transcode reaper: переставлено {requeued}, "
                    f"провалено {failed}"
                )
        except Exception as e:
            logger.warning(f"⚠️ Ошибка video-post transcode reaper: {e}")


async def _company_discount_expiry_loop(pool) -> None:
    """Закрывает скидки компаний, срок которых вышел (NEC-612).

    Первый проход — сразу при старте, а не через интервал: сервис
    перезапускается на каждой выкладке. Карточка и заказ скидку после срока не
    видят и без этого цикла (формула смотрит на ends_at); он пишет истечение
    в журнал. Поиск скидку не показывает, переиндексация не нужна.
    """
    from app.services.company_discounts import expire_due_discounts
    while True:
        try:
            await expire_due_discounts(pool)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Company discount expiry pass failed")
        await asyncio.sleep(app_settings.COMPANY_DISCOUNT_EXPIRY_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # До первого запроса: всё, что начато раньше, бросил прошлый процесс.
    booted_at = datetime.now(UTC)
    mode = "РАЗРАБОТКА" if app_settings.is_dev else "ПРОДАКШЕН"
    logger.info(f"🚀 Запуск приложения в режиме {mode}")
    
    try:
        app.state.pool = await connect_db()
        logger.info("✅ Подключение к БД установлено")
    except Exception as e:
        # connect_db уже залогировал понятную причину (БД недоступна / не запущена)
        logger.error(f"❌ Не удалось подключиться к БД — приложение не может стартовать: {e}")
        raise

    try:
        app.state.redis = await create_redis_pool()
        logger.info("✅ Подключение к Redis установлено")
    except Exception as e:
        logger.error(
            f"❌ Redis недоступен ({app_settings.REDIS_URL}). "
            f"Убедитесь, что Redis запущен (например, `docker compose up -d`). Причина: {e!r}"
        )
        raise

    try:
        app.state.vk_client_ios = VKIDClient(platform="ios")
        app.state.vk_client_android = VKIDClient(platform="android")
        app.state.yandex_client = YandexIDClient()
        from app.clients import s3 as s3_client
        await s3_client.init_client()
        from app.clients import visual_search as visual_search_client
        await visual_search_client.init_client()
        # Клиент отчётов аналитики: соединение не проверяется на старте
        # намеренно — недоступная аналитика должна ломать свой экран (503), а
        # не мешать приложению подняться.
        from app.clients import analytics as analytics_client
        await analytics_client.init_client()
        from app.clients import notifications as notifications_client
        await notifications_client.init_client()
        # Клиент App Store Connect API: им вебхук дочитывает номер выпущенной
        # версии (в доставке его нет). Ключ на старте не проверяется — «пинга»
        # у него нет, а нужен он только в момент доставки.
        from app.clients import appstore_api as appstore_api_client
        await appstore_api_client.init_client()
        from app.clients import google_play as google_play_client
        await google_play_client.init_client()
        logger.info("✅ OAuth и медиа-клиенты инициализированы")
    except Exception as e:
        logger.error(f"❌ Не удалось инициализировать клиентов (OAuth/MediaBucket): {e}")
        raise

    # Уведомления о заказах на сайте: без ключей канал молча выключен, с
    # несовпадающей парой молча не доставляет — обе беды видны только здесь.
    from app.clients import webpush as webpush_client
    webpush_client.log_channel_state()

    try:
        from app.typesense.setup_collections import setup_search_key
        await asyncio.to_thread(setup_search_key)
        logger.info("✅ Typesense search key инициализирован")
    except Exception as e:
        logger.warning(f"⚠️ Не удалось инициализировать Typesense search key: {e}")

    from app.typesense import sync as typesense_sync

    cleanup_task = asyncio.create_task(_session_cleanup_loop(app.state.pool))
    account_cleanup_task = asyncio.create_task(
        _account_cleanup_loop(app.state.pool, app.state.redis)
    )
    activity_retention_task = asyncio.create_task(_activity_retention_loop(app.state.pool))
    notification_revocations_task = None
    if notifications_client.enabled():
        from app.repositories.notification_revocations import NotificationRevocationRepository
        from app.services.notification_revocations import run as run_notification_revocations

        notification_revocations_task = asyncio.create_task(
            run_notification_revocations(NotificationRevocationRepository(app.state.pool))
        )
    filter_layer_task = asyncio.create_task(_filter_layer_nightly_loop(app.state.pool))
    customer_anonymize_task = asyncio.create_task(_customer_account_anonymize_loop(app.state.pool))
    from app.services.payment_poller import payment_poller_loop
    payment_poller_task = asyncio.create_task(payment_poller_loop(app.state.pool))
    photo_reaper_task = asyncio.create_task(
        _photo_generation_reaper_loop(app.state.pool, booted_at)
    )
    specialist_reconciliation_task = asyncio.create_task(
        typesense_sync.specialist_reconciliation_loop(app.state.pool)
    )
    video_post_reaper_task = asyncio.create_task(
        _video_post_pending_reaper_loop(app.state.pool)
    )
    video_post_transcode_reaper_task = asyncio.create_task(
        _video_post_transcode_reaper_loop(app.state.pool)
    )
    from app.realtime.procurement_events import ProcurementEvents

    app.state.procurement_events = ProcurementEvents(getattr(app.state, "redis", None))
    procurement_categorizer_task = asyncio.create_task(
        _procurement_categorizer_loop(app.state.pool, app.state.procurement_events)
    )
    procurement_file_reaper_task = asyncio.create_task(
        _procurement_file_reaper_loop(app.state.pool)
    )
    company_discount_expiry_task = asyncio.create_task(
        _company_discount_expiry_loop(app.state.pool)
    )

    from app.services.feed.loops import feed_catalog_loop, feed_quality_loop, feed_stats_loop
    feed_quality_task = asyncio.create_task(feed_quality_loop(app.state.pool))
    feed_stats_task = asyncio.create_task(feed_stats_loop(app.state.pool))
    feed_catalog_task = asyncio.create_task(feed_catalog_loop(app.state.pool))

    # Опрос Google Play о раскатанной версии Android. Рубильник — на случай,
    # когда ключ сервисного аккаунта не смонтирован: без него каждый заход
    # писал бы в лог одну и ту же ошибку.
    play_version_task = None
    if app_settings.PLAY_VERSION_POLL_ENABLED and app_settings.GOOGLE_PLAY_SERVICE_ACCOUNT_JSON:
        play_version_task = asyncio.create_task(_play_version_poll_loop(app.state.pool))
    else:
        logger.info("Опрос версии Google Play выключен")

    # Установки по данным магазинов. Рубильник отдельный от опроса версии:
    # источников тут два, и ключа Apple хватает, чтобы тянуть iOS, даже когда
    # бакет Google не настроен. Полностью выключается, только если нет ни
    # одного ключа — иначе цикл крутился бы вхолостую.
    store_installs_task = None
    if app_settings.STORE_INSTALLS_SYNC_ENABLED and (
        app_settings.APPSTORE_API_PRIVATE_KEY
        or app_settings.GOOGLE_PLAY_SERVICE_ACCOUNT_JSON
    ):
        store_installs_task = asyncio.create_task(
            _store_installs_sync_loop(app.state.pool)
        )
    else:
        logger.info("Тянучка установок из магазинов выключена")

    # Сторож баланса Yandex Cloud. Только на проде: платёжный аккаунт один на
    # все стенды, и локальный запуск с тем же ключом слал бы второй push о той
    # же нехватке (Redis у него свой, общей памяти о сказанном нет).
    yandex_cloud_balance_task = None
    if (
        app_settings.is_prod
        and app_settings.YANDEX_CLOUD_BALANCE_WATCH_ENABLED
        and app_settings.INTEGRATIONS_BASE_URL
        and getattr(app.state, "redis", None) is not None
    ):
        yandex_cloud_balance_task = asyncio.create_task(
            _yandex_cloud_balance_loop(app.state.redis)
        )
    else:
        logger.info("Сторож баланса Yandex Cloud выключен")

    # Сторож связи с GPTunnel. Только на проде, как сторож баланса облака:
    # ключ один на все стенды, и локальный запуск слал бы второй push о том же
    # сбое, а его журнал лёг бы в другую базу.
    gptunnel_health_task = None
    if (
        app_settings.is_prod
        and app_settings.GPTUNNEL_HEALTH_WATCH_ENABLED
        and app_settings.INTEGRATIONS_BASE_URL
    ):
        gptunnel_health_task = asyncio.create_task(_gptunnel_health_loop(app.state.pool))
    else:
        logger.info("Сторож связи с GPTunnel выключен")

    # Письма-отказы. Только прод: ящик отправителя один на все стенды, и локальный
    # запуск пометил бы отказы прочитанными, записав их в свою базу.
    email_bounce_task = None
    if app_settings.is_prod and app_settings.BOUNCE_POLL_ENABLED and app_settings.SMTP_USER:
        email_bounce_task = asyncio.create_task(_email_bounce_poll_loop(app.state.pool))
    else:
        logger.info("Разбор писем-отказов выключен")

    # Живой чат поддержки: издатель событий и реестр WebSocket-соединений.
    # Хаб сам подписывается на Redis-канал; без Redis он просто не стартует, и
    # чат тихо деградирует до опроса, а не падает.
    from app.realtime.support_events import SupportEvents
    from app.realtime.support_hub import SupportHub

    app.state.support_events = SupportEvents(getattr(app.state, "redis", None))
    app.state.support_hub = SupportHub(
        redis=getattr(app.state, "redis", None),
        pool=getattr(app.state, "pool", None),
    )
    await app.state.support_hub.start()

    yield

    if getattr(app.state, "support_hub", None):
        await app.state.support_hub.stop()

    cleanup_task.cancel()
    account_cleanup_task.cancel()
    activity_retention_task.cancel()
    filter_layer_task.cancel()
    customer_anonymize_task.cancel()
    payment_poller_task.cancel()
    photo_reaper_task.cancel()
    specialist_reconciliation_task.cancel()
    video_post_reaper_task.cancel()
    video_post_transcode_reaper_task.cancel()
    procurement_categorizer_task.cancel()
    procurement_file_reaper_task.cancel()
    company_discount_expiry_task.cancel()
    feed_quality_task.cancel()
    feed_stats_task.cancel()
    feed_catalog_task.cancel()
    try:
        await cleanup_task
    except asyncio.CancelledError:
        pass
    try:
        await activity_retention_task
    except asyncio.CancelledError:
        pass
    try:
        await filter_layer_task
    except asyncio.CancelledError:
        pass
    try:
        await account_cleanup_task
    except asyncio.CancelledError:
        pass
    try:
        await customer_anonymize_task
    except asyncio.CancelledError:
        pass
    try:
        await payment_poller_task
    except asyncio.CancelledError:
        pass
    try:
        await photo_reaper_task
    except asyncio.CancelledError:
        pass
    try:
        await specialist_reconciliation_task
    except asyncio.CancelledError:
        pass
    try:
        await video_post_reaper_task
    except asyncio.CancelledError:
        pass
    try:
        await procurement_categorizer_task
    except asyncio.CancelledError:
        pass
    try:
        await procurement_file_reaper_task
    except asyncio.CancelledError:
        pass
    try:
        await video_post_transcode_reaper_task
    except asyncio.CancelledError:
        pass
    try:
        await company_discount_expiry_task
    except asyncio.CancelledError:
        pass
    try:
        await feed_quality_task
    except asyncio.CancelledError:
        pass
    try:
        await feed_stats_task
    except asyncio.CancelledError:
        pass
    try:
        await feed_catalog_task
    except asyncio.CancelledError:
        pass
    if play_version_task is not None:
        play_version_task.cancel()
        try:
            await play_version_task
        except asyncio.CancelledError:
            pass
    if email_bounce_task is not None:
        email_bounce_task.cancel()
        try:
            await email_bounce_task
        except asyncio.CancelledError:
            pass
    if gptunnel_health_task is not None:
        gptunnel_health_task.cancel()
        try:
            await gptunnel_health_task
        except asyncio.CancelledError:
            pass
    if yandex_cloud_balance_task is not None:
        yandex_cloud_balance_task.cancel()
        try:
            await yandex_cloud_balance_task
        except asyncio.CancelledError:
            pass
    if store_installs_task is not None:
        store_installs_task.cancel()
        try:
            await store_installs_task
        except asyncio.CancelledError:
            pass
    if notification_revocations_task is not None:
        notification_revocations_task.cancel()
        try:
            await notification_revocations_task
        except asyncio.CancelledError:
            pass
    await typesense_sync.drain_background_tasks()

    from app.typesense.client import close_typesense_clients
    await asyncio.to_thread(close_typesense_clients)

    from app.clients.payment_gateway import close_http_client
    await close_http_client()
    from app.clients import integrations as integrations_client
    await integrations_client.close_http_client()

    logger.info("🛑 Остановка приложения...")
    # Безопасно закрываем пул, если он был создан
    if getattr(app.state, "vk_client_ios", None):
        await app.state.vk_client_ios.aclose()
    if getattr(app.state, "vk_client_android", None):
        await app.state.vk_client_android.aclose()
    if getattr(app.state, "yandex_client", None):
        await app.state.yandex_client.aclose()
    from app.clients import s3 as s3_client
    await s3_client.close_client()
    from app.clients import visual_search as visual_search_client
    await visual_search_client.close_client()
    from app.clients import analytics as analytics_client
    await analytics_client.close_client()
    await notifications_client.close_client()
    from app.clients import appstore_api as appstore_api_client
    await appstore_api_client.close_client()
    from app.clients import google_play as google_play_client
    await google_play_client.close_client()
    await imports_router.close_syncdb_client()
    if getattr(app.state, "redis", None):
        await app.state.redis.aclose()
        logger.info("✅ Соединение с Redis закрыто")
    if getattr(app.state, "pool", None):
        await app.state.pool.close()
        logger.info("✅ Соединение с БД закрыто")

app = FastAPI(
    title="Благоустрой",
    lifespan=lifespan,
    # Swagger/OpenAPI отдают полную карту API (пути, схемы, админские ручки).
    # Обфусцированный путь — не контроль доступа, поэтому в проде их просто нет.
    docs_url="/ghyenfgfk/docs" if app_settings.is_dev else None,
    openapi_url="/ghyenfgfk/openapi.json" if app_settings.is_dev else None,
    redoc_url=None,
)

Instrumentator().instrument(app).expose(app)
# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

@app.exception_handler(NotFoundError)
async def not_found_error_handler(request: Request, exc: NotFoundError):
    return JSONResponse(
        status_code=404,
        content={"detail": str(exc)},
    )

@app.exception_handler(ForbiddenError)
async def forbidden_error_handler(request: Request, exc: ForbiddenError):
    return JSONResponse(
        status_code=403,
        content={"detail": str(exc)},
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    sanitized = []
    for error in errors:
        if error["type"] == "string_too_short" and any("password" in str(loc).lower() for loc in error.get("loc", [])):
            error["msg"] = "Пароль должен содержать не менее 8 символов"
        if error["type"] in ("greater_than_equal", "less_than_equal") and any(
            "experience_years" in str(loc) for loc in error.get("loc", [])
        ):
            limit = error.get("ctx", {}).get("ge") or error.get("ctx", {}).get("le")
            if error["type"] == "greater_than_equal":
                error["msg"] = "Опыт работы не может быть отрицательным"
            else:
                error["msg"] = f"Опыт работы не может превышать {limit} лет"
        if any("idempotency_key" in str(loc) for loc in error.get("loc", [])):
            if error["type"] == "string_too_short":
                error["msg"] = "Ключ идемпотентности должен содержать не менее 8 символов"
            elif error["type"] == "string_too_long":
                error["msg"] = "Ключ идемпотентности не должен превышать 128 символов"
            elif error["type"] == "missing":
                error["msg"] = "Не указан ключ идемпотентности"
        if error["type"] in ("greater_than", "int_parsing", "missing") and any(
            str(loc) == "amount" for loc in error.get("loc", [])
        ):
            if error["type"] == "greater_than":
                error["msg"] = "Сумма пополнения должна быть больше нуля"
            elif error["type"] == "int_parsing":
                error["msg"] = "Сумма пополнения должна быть целым числом (в копейках)"
            else:
                error["msg"] = "Не указана сумма пополнения"
        # input может содержать bytes (сырой body) или чувствительные данные — не отдаём клиенту
        # ctx может содержать объекты Exception (не JSON-сериализуемые) — конвертируем в строки
        filtered: dict = {}
        for k, v in error.items():
            if k == "input":
                continue
            if k == "ctx" and isinstance(v, dict):
                filtered[k] = {
                    ck: cv if isinstance(cv, (str, int, float, bool, type(None))) else str(cv)
                    for ck, cv in v.items()
                }
            else:
                filtered[k] = v
        sanitized.append(filtered)
    return JSONResponse(
        status_code=422,
        content={"detail": sanitized},
    )


# Доверяем X-Forwarded-For только от nginx внутри Docker-сети (172.16.0.0/12).
# Прямые запросы с подделанным заголовком будут игнорироваться.
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=["172.16.0.0/12"])


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Логирует запросы с реальным IP клиента (после ProxyHeadersMiddleware)."""
    async def dispatch(self, request: Request, call_next):
        start = time.monotonic()
        # Маршрут — в контекст запроса до обработки: алерты из нижних слоёв
        # (лимиты обработки изображений) сообщают, какой эндпоинт дёргали.
        request_context.set_route(request.method, request.url.path)
        response = await call_next(request)
        ms = (time.monotonic() - start) * 1000
        # Присутствие в приложении: запрос с X-Device-Id — это «устройство живо
        # в эту минуту». Fire-and-forget, после ответа обработчика, чтобы
        # зависимости auth успели запомнить мобильный аккаунт в request.state.
        app_activity.touch_from_request(request)
        client_ip = request.client.host if request.client else "unknown"
        logger.info(
            f"{client_ip} - \"{request.method} {request.url.path}\" "
            f"{response.status_code} ({ms:.0f}ms)"
        )
        return response


app.add_middleware(AccessLogMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=app_settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Роутеры
# Публичный API живёт под двумя видами префиксов:
#   * /api/vN — явные, зафиксированные версии. Мобильное приложение ВСЕГДА ходит
#     сюда: установленная сборка навсегда остаётся на своей версии и не ломается
#     при выходе новой.
#   * /api    — «текущая» версия без номера (latest). Удобно для веб-фронта: он
#     деплоится атомарно с бэком, «застрявших» установок не бывает, поэтому всегда
#     получает свежак без правки путей.
# Сейчас latest == v1, поэтому оба префикса ведут на build_v1.
# При выходе v2: добавить `app.include_router(build_v2(), prefix="/api/v2")` и
# перевесить latest — заменить build_v1() в строке latest на build_v2().
app.include_router(build_v1(), prefix="/api/v1")  # зафиксированная v1
app.include_router(build_v1(), prefix="/api")     # latest (== v1)
# Только веб: под /api, но не под /api/vN (см. build_web).
app.include_router(build_web(), prefix="/api")

# Постбэк AppMetrica об установке и админское чтение собранного. Вне
# версионирования намеренно: ссылку на /api/am-callback настраивает чужой
# кабинет, и версия в ней означала бы, что смена latest ломает уже настроенный
# постбэк у партнёра. Мобильное приложение сюда не ходит вовсе.
app.include_router(app_installs_router.router, prefix="/api")

# Установки по данным самих магазинов — только чтение собранного тянучкой.
# Отдельным роутером, а не ручкой в соседнем: там наш счётчик с разбивкой по
# компаниям, здесь счётчик магазина, у которого компании нет и быть не может.
app.include_router(store_installs_router.router, prefix="/api")

# Вебхук App Store Connect о состоянии версии приложения. Вне версионирования по
# той же причине, что и постбэк выше: адрес /api/appstoreconnect вбит в кабинете
# Apple, и версия в нём означала бы, что смена latest ломает уже настроенный
# вебхук. Мобильное приложение сюда не ходит.
app.include_router(appstore_connect_router.router, prefix="/api")

# Аналитика контента платформы (статьи и ролики) — админский экран. Рядом с
# установками и вне версионирования по той же причине: ходит сюда только наша
# админка, мобильного клиента у этих ручек нет.
app.include_router(admin_content_analytics_router.router, prefix="/api")

# Лента проектов глазами приложения — админский экран /admin/feed-preview.
# Ручка подписывает запрос в настоящий /api/v1/projects/feed секретом
# приложения, поэтому закрыта require_admin целиком и при любом ENV.
app.include_router(admin_feed_preview_router.router, prefix="/api")

# Internal — service-to-service контракты с catalog-importer. Вне версионирования.
app.include_router(internal_router.router)
app.include_router(attribute_normalization_router.internal_router)
app.include_router(search_hints_router.router)
app.include_router(internal_router.rooms_router, prefix="/api")
app.include_router(internal_room_mcp.router, prefix="/api")

# Урезанная OpenAPI-спека для разработчика мобильного приложения. Строго после
# всех include_router — она собирается из уже смонтированных путей. Работает при
# любом ENV, в отличие от docs_url/openapi_url выше: в этом её смысл — забрать
# спеку с боевого стенда. Защищена тем же, чем и Swagger, и снаружи приложения —
# allow-list'ом nginx на /ghyenfgfk/, внутри которого лежит её путь.
register_mobile_openapi(app)

# Статика (логотипы и т.д.)
os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/api/debug-sentry", include_in_schema=False)
async def debug_sentry(current_user: AdminUserDep):
    """Проверка доставки событий в GlitchTip. Только для админа/сервисного токена:
    публичный вариант позволял бесплатно выжигать квоту проекта одним GET в цикле."""
    raise Exception("Тест GlitchTip — работает!")


@app.get("/api/health")
async def api_health():
    return {"status": "ok"}


@app.get("/health")
async def health() -> dict:
    status = {"database": "unknown", "redis": "unknown"}

    try:
        async with app.state.pool.acquire() as conn:
            await conn.execute("SELECT 1")
        status["database"] = "connected"
    except Exception as e:
        logger.error(f"Проверка БД не прошла: {e}")
        status["database"] = "disconnected"

    try:
        await app.state.redis._client.ping()
        status["redis"] = "connected"
    except Exception as e:
        logger.warning(f"Проверка Redis не прошла: {e}")
        status["redis"] = "degraded"

    status["s3"] = "configured" if app_settings.S3_ACCESS_KEY else "unconfigured"

    http_status = 200 if status["database"] == "connected" else 503
    return JSONResponse(
        status_code=http_status,
        content={"status": "healthy" if http_status == 200 else "unhealthy", **status},
    )


