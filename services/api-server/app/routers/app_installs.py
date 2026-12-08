"""Установки приложения по партнёрским ссылкам: postback AppMetrica.

Две ручки, намеренно разной природы:

  * `GET /am-callback` — приём постбэка. Вызывает его AppMetrica, а не наше
    приложение, поэтому здесь нет ни HMAC-подписи, ни сессии: чужой сервис
    подписывать наши запросы не умеет. Единственная проверка — общий секрет в
    строке запроса (`token`), сравнение constant-time;
  * `GET /admin/analytics/installs` — чтение собранного, под обычной админской
    авторизацией. Данные лежат в БД сервиса аналитики, куда api-server не ходит
    (см. app/clients/analytics.py), поэтому ручка — тонкая обёртка над его
    внутренним API.

**Зачем это вообще, если атрибуцию считает AppMetrica.** Аудиторные метрики её
и есть — второй счётчик DAU/MAU мы сознательно не строим (см. routers/
analytics.py). Но связать установку с НАШЕЙ компанией она не может: компания
едет в трекинговой ссылке партнёра параметром `ref` и смысл имеет только на
нашей стороне. Ровно это и собирается — «сколько установок пришло и от какой
компании».

Путь события: postback → Redis Stream `analytics:app_install` → воркер
аналитики → таблица `app_installs` (миграция 022 сервиса аналитики). Тот же
транспорт, что у остальной аналитики, но отдельная таблица, а не `events`: у
установки нет ни entity_type, ни action, идентификатор устройства у неё чужой
(AppMetrica, не наш UUID), а терять её по сроку хранения сырья нельзя.

**Ответ 200 почти всегда.** AppMetrica ретраит постбэк, пока не получит 200, и
ретраи здесь полезны — потому их и не подавляем. Осмысленных отказов у ручки
два, и они разные: неверный токен это 403 навсегда (ретраить нечего), а
постбэк без device_id — 200, потому что повтор не починит шаблон ссылки, а 4xx
заставил бы AppMetrica долбиться в неё сутками. Про сбой Redis ручка не знает
вовсе: XADD у нас fire-and-forget и молчит о сбое сам (SafeRedis), так что
различить «записано» и «потеряно» ей нечем. Дедупликация ретраев — по
`transaction_id`, на стороне воркера (миграция 024 сервиса аналитики).
"""
from __future__ import annotations

import time
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.clients import analytics as analytics_client
from app.config import settings
from app.database import get_db_pool
from app.redis import SafeRedis, get_redis
from app.repositories.companies import CompanyRepository
from app.utils.admin_auth import AdminUserDep
from app.utils.logging import get_logger
from app.utils.token_compare import tokens_match

router = APIRouter(tags=["App Installs"])
logger = get_logger("routers.app_installs")

# Стрим установок. Имя обязано совпадать с воркером — InstallStream в
# services/analytics/internal/worker/worker.go и STREAMS в его конфиге:
# стрим, которого он не читает, копится в Redis до MAXLEN и молча теряется.
_INSTALL_STREAM = "analytics:app_install"

# Стрим переходов по партнёрским ссылкам. Имя обязано совпадать с воркером —
# ClickStream в services/analytics/internal/worker/worker.go и defaultStreams в
# его конфиге: стрим, которого он не читает, копится в Redis до MAXLEN и молча
# теряется.
_CLICK_STREAM = "analytics:app_click"

# Та же приблизительная длина, что у остальных стримов аналитики.
_STREAM_MAXLEN = 10_000

# Потолки длины значений из строки запроса. Дублируются на стороне воркера
# (defense in depth): значения приходят от чужого сервиса и попадают в таблицу,
# которая живёт вечно.
_MAX_DEVICE_ID = 128
_MAX_CLICK_ID = 128
_MAX_NAME = 255
_MAX_OS = 32
_MAX_MODEL = 128
_MAX_TS = 32
_MAX_REF = 64
_MAX_MATCH_TYPE = 32
_MAX_TRANSACTION_ID = 128
_MAX_CLICK_UID = 64
_MAX_PLATFORM = 16
# User-Agent длиннее прочих намеренно: у мобильных WebView он длинный, а
# обрезанный UA перестаёт отличать бота от человека — то единственное, ради чего
# он и хранится (миграция 025 сервиса аналитики).
_MAX_USER_AGENT = 512

# Кэш «токен ссылки → id компании». Токен неизменен, пока его не ротировали
# вручную, поэтому TTL длинный: сутки. Ротация до его истечения означает, что
# старая ссылка ещё сутки будет привязываться к прежней компании — приемлемо
# рядом с тем, что она вообще жила в чужих креативах месяцами.
# Значение кэша — "<id>:<название>": разбору постбэка хватает id, редиректу
# `/r/{ref}` нужно ещё и название. Держать два ключа на один токен значило бы
# два похода в Redis там, где хватает одного. Название компании может содержать
# двоеточие, поэтому разбор идёт split(":", 1).
_REF_CACHE_PREFIX = "am:refc:"
_REF_CACHE_TTL = 86_400


def _clean(value: str | None, max_len: int) -> str:
    """Обрезка и отсев неразрешившихся макросов.

    AppMetrica подставляет значения в шаблон ссылки; чего она не знает, доезжает
    как литерал «{macro_name}». Записывать такое значило бы завести в данных
    компанию с именем «{company_name}» — поэтому значение в фигурных скобках
    отбрасывается целиком, а не чистится.
    """
    if not value:
        return ""
    value = value.strip()
    if value.startswith("{") and value.endswith("}"):
        return ""
    return value[:max_len]


async def _company_by_ref(
    ref: str, redis: SafeRedis, pool: asyncpg.Pool
) -> tuple[int | None, str]:
    """Токен из партнёрской ссылки → числовой id компании и её название.

    Название нужно только редиректу `/r/{ref}` (он подставляет его в ссылку
    AppMetrica параметром `company_name`); постбэку хватает id. Отдаётся оно
    обоим, потому что берётся тем же запросом и лежит в том же кэше: второй
    ключ на тот же токен означал бы второй поход в Redis ради поля, которое уже
    прочитано.

    Токен подменяет id ТОЛЬКО в самой ссылке: в стрим аналитики и в её таблицу
    `app_installs` уезжает число. Разрешать его больше негде — у сервиса
    аналитики нет доступа к `mydb` и не должно быть, а колонка company_id там
    BIGINT.

    Кэш в Redis, потому что до этой ручки постбэк не трогал БД вовсе — только
    XADD. Поход в mydb на каждую установку добавил бы запрос на пути внешнего
    сервиса, который ретраит всё, что ответило не 200.

    Промахи не кэшируются намеренно: ручка закрыта общим секретом, потока
    выдуманных токенов взяться неоткуда, а вот компания, созданная минуту
    назад, обязана привязываться сразу, без ожидания протухания «нет такой».

    Недоступность БД — это (None, ""), то есть установка без компании. Отказ был
    бы хуже вдвойне: AppMetrica ушла бы в ретраи, а сам факт установки —
    единственное, что нельзя восстановить потом, — не попал бы в стрим вообще.
    Редирект `/r/` относится к этому так же: уводит в магазин без подписи, а не
    показывает ошибку — ссылка партнёра важнее названия в отчёте.
    """
    cached = await redis.get(f"{_REF_CACHE_PREFIX}{ref}")
    if cached:
        raw_id, _, name = cached.partition(":")
        if raw_id.isdigit():
            return int(raw_id), name

    try:
        record = await CompanyRepository(pool).get_by_ref_token(ref)
    except Exception as e:  # noqa: BLE001 — см. докстринг: установка важнее подписи
        logger.error("не удалось разобрать ref=%r партнёрской ссылки: %r", ref, e)
        return None, ""

    if not record:
        return None, ""

    company_id = record["id"]
    name = record["name"] or ""
    await redis.set(
        f"{_REF_CACHE_PREFIX}{ref}", f"{company_id}:{name}", ex=_REF_CACHE_TTL
    )
    return company_id, name


@router.get(
    "/am-callback",
    status_code=status.HTTP_200_OK,
    summary="Postback AppMetrica об установке приложения",
    description=(
        "Вызывается сервисом AppMetrica по ссылке, настроенной в его кабинете. "
        "Авторизация — общий секрет параметром `token`. Возвращает 200 всегда, "
        "кроме неверного токена: AppMetrica ретраит всё, что ответило не 200."
    ),
)
async def appmetrica_callback(
    token: Annotated[str, Query(description="Общий секрет (APPMETRICA_TOKEN)")] = "",
    ref: Annotated[str, Query(description="Токен компании из ссылки")] = "",
    company_name: Annotated[str, Query(description="Название компании")] = "",
    device_id: Annotated[str, Query(description="appmetrica_device_id")] = "",
    install_ts: Annotated[str, Query(description="install_timestamp, секунды")] = "",
    os: Annotated[str, Query(description="os_name")] = "",
    click_id: Annotated[str, Query(description="click_id, атрибуция по клику")] = "",
    click_ts: Annotated[str, Query(description="click_timestamp, секунды")] = "",
    transaction_id: Annotated[
        str, Query(description="transaction_id, ключ дедупликации ретраев")
    ] = "",
    model: Annotated[str, Query(description="device_model")] = "",
    match_type: Annotated[
        str, Query(description="Способ атрибуции: referrer | fingerprint | identifier")
    ] = "",
    redis: SafeRedis = Depends(get_redis),
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    if not settings.APPMETRICA_TOKEN:
        # Токен не настроен — ручка закрыта, а не открыта всем: пустой секрет
        # иначе совпал бы с пустым параметром.
        logger.error("APPMETRICA_TOKEN не задан — постбэк отклонён")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Приём постбэков не настроен",
        )
    # tokens_match сравнивает в БАЙТАХ: compare_digest на str падает
    # TypeError'ом, если в строке есть не-ASCII, а token приезжает из строки
    # запроса — то есть один `?token=привет` превращал бы отказ в 500 и событие
    # в GlitchTip.
    if not tokens_match(token, settings.APPMETRICA_TOKEN):
        logger.warning("Неверный токен постбэка AppMetrica")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Неверный токен"
        )

    device = _clean(device_id, _MAX_DEVICE_ID)
    if not device:
        # Без устройства строка не отвечает даже на вопрос «кто установил».
        logger.warning("Постбэк без device_id — пропуск | ref=%s", ref)
        return {"status": "ignored"}

    fields: dict[str, str] = {
        "device_id": device,
        "received_ts": str(int(time.time() * 1000)),
    }
    # Компания приезжает одним параметром — `ref`, непрозрачным токеном из
    # ссылки (миграция 156). Числового `company_id`, который лежал в ссылках до
    # неё, здесь нет намеренно: ни одной такой ссылки наружу не ушло, и ветка
    # под неё была бы кодом, который никогда не исполнится, — а значит, и не
    # проверится. Шаблон постбэка в кабинете AppMetrica обязан ссылаться на
    # `{ref}`; со старым `{company_id}` установки поедут без компании.
    #
    # В стрим уходит ЧИСЛО: в БД аналитики company_id — BIGINT, и разрешить
    # токен можно только здесь — у сервиса аналитики доступа к mydb нет.
    raw_ref = _clean(ref, _MAX_REF)
    if raw_ref:
        resolved, _ = await _company_by_ref(raw_ref, redis, pool)
        if resolved:
            fields["company_id"] = str(resolved)
        else:
            # Токена нет в mydb (компанию удалили, ссылку исказили) либо БД не
            # ответила. Обе ветки — «установку записать, компанию не знаем»:
            # факт установки не восстановить ничем, подпись — потеря меньшая.
            logger.warning(
                "Постбэк с неизвестным ref=%r — установка без компании", raw_ref
            )

    # transaction_id — основной ключ дедупликации ретраев. click_id им был до
    # миграции 024 и на Android не работал ни разу: атрибуция там идёт через
    # Google Play Install Referrer, объекта клика не создаётся, и макрос
    # {click_id} приезжает пустым («недоступен для неатрибуцированных
    # постбеков» — это как раз про него). Так что каждый ретрай писал новую
    # строку, а завышенный installs при неизменном devices выглядит ровно как
    # накрутка партнёром. {transaction_id} таким ограничением не связан и
    # уникален на наступление установки, а не на попытку доставки.
    #
    # click_id остаётся: он всё ещё говорит, была ли атрибуция по клику, и всё
    # ещё дедуплицирует строки, записанные до 024.
    for key, value, max_len in (
        ("company_name", company_name, _MAX_NAME),
        ("click_id", click_id, _MAX_CLICK_ID),
        ("click_ts", click_ts, _MAX_TS),
        ("transaction_id", transaction_id, _MAX_TRANSACTION_ID),
        ("install_ts", install_ts, _MAX_TS),
        ("os", os, _MAX_OS),
        ("model", model, _MAX_MODEL),
        ("match_type", match_type, _MAX_MATCH_TYPE),
    ):
        cleaned = _clean(value, max_len)
        if cleaned:
            fields[key] = cleaned

    await redis.xadd(_INSTALL_STREAM, fields, maxlen=_STREAM_MAXLEN)
    logger.info(
        "Установка приложения | company_id=%s device=%s tx=%s match=%s",
        fields.get("company_id", "-"),
        device,
        fields.get("transaction_id", "-"),
        fields.get("match_type", "-"),
    )
    return {"status": "ok"}


class AppClickIn(BaseModel):
    """Переход по партнёрской ссылке, присланный редиректом `/r/{ref}`.

    Тело, а не строка запроса: сюда едет User-Agent, а он длиннее, чем принято
    складывать в URL, и попадал бы в логи целиком на каждом переходе.
    """

    ref: str = Field("", description="Токен компании из ссылки (ref_token)")
    click_uid: str = Field("", description="UUID перехода — ключ дедупликации")
    platform: str = Field("", description="ios | android | desktop, решает роут по UA")
    user_agent: str = Field("", description="User-Agent как есть")
    clicked_ts: int | None = Field(None, description="Момент перехода, миллисекунды")


@router.post(
    "/am-click",
    status_code=status.HTTP_200_OK,
    summary="Переход по партнёрской ссылке компании",
    description=(
        "Внутренняя ручка: её зовёт редирект `/r/{ref}` во frontend-next перед "
        "тем, как увести человека в AppMetrica. Пишет переход в аналитику и "
        "возвращает название компании, которое роут подставит в ссылку."
    ),
)
async def app_click(
    payload: AppClickIn,
    redis: SafeRedis = Depends(get_redis),
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    """Записать переход и вернуть название компании для ссылки AppMetrica.

    **Ручка внутренняя, и закрыта она конфигом nginx, а не секретом.** Наружу
    `/api/am-click` не проксируется (см. services/nginx/default.conf), а
    frontend-next ходит к api-server напрямую по внутреннему адресу, минуя
    nginx. Секрет в духе APPMETRICA_TOKEN здесь дал бы иллюзию защиты: сам
    редирект `/r/{ref}` публичен по назначению, и накрутить переходы можно
    просто дёргая его. Смысл закрытия в другом — не дать присылать сюда
    ВЫДУМАННЫЕ user_agent и platform, то есть отравить ровно то поле, по
    которому потом отсеиваются боты.

    Ответ отдаётся всегда и как можно быстрее: на том конце человек ждёт
    редиректа в магазин. Поэтому здесь нет ни одной ветки с отказом — ни
    неизвестный токен, ни лежащая mydb, ни молчащий Redis не превращаются в
    ошибку. В худшем случае переход не запишется, а ссылка соберётся без
    подписи компании; установка по ней всё равно привяжется — её компанию
    разрешает постбэк, отдельно и позже.

    `company_name` в ответе — НАСТОЯЩЕЕ название из mydb, не slug. Slug строит
    вызывающий (`slugifyCompanyName` во frontend-next) и он же кладёт его в
    ссылку: транслит — компромисс ради читаемости URL в чужом рекламном
    кабинете, а не формат хранения, и второй его реализацией на Python мы
    завели бы два расходящихся написания одного имени. `company_id` едет рядом
    ровно ради его запасного значения `company_<id>`: название из одних эмодзи
    даёт пустой slug, а пустой параметр в ссылке AppMetrica отбросит и оставит
    установку в отчёте вообще без подписи.
    """
    ref = _clean(payload.ref, _MAX_REF)
    company_id: int | None = None
    company_name = ""
    if ref:
        company_id, company_name = await _company_by_ref(ref, redis, pool)

    fields: dict[str, str] = {"received_ts": str(int(time.time() * 1000))}
    if company_id:
        fields["company_id"] = str(company_id)
    # В app_clicks название пишется как есть, в отличие от app_installs, где
    # лежит slug. Разница не в аккуратности, а в источнике: у установки имя —
    # то, что реально приехало в постбэке из чужой ссылки, единственный след
    # того, по какой ссылке она пришла. Здесь имя мы читаем из своей же БД в
    # момент перехода, и заменять его транслитом было бы порчей ради симметрии.
    for key, value, max_len in (
        ("company_name", company_name, _MAX_NAME),
        ("click_uid", payload.click_uid, _MAX_CLICK_UID),
        ("platform", payload.platform, _MAX_PLATFORM),
        ("user_agent", payload.user_agent, _MAX_USER_AGENT),
    ):
        cleaned = _clean(value, max_len)
        if cleaned:
            fields[key] = cleaned
    if payload.clicked_ts and payload.clicked_ts > 0:
        fields["clicked_ts"] = str(payload.clicked_ts)

    await redis.xadd(_CLICK_STREAM, fields, maxlen=_STREAM_MAXLEN)
    return {"company_id": company_id, "company_name": company_name}


async def _attach_companies(report: dict, repo: CompanyRepository) -> None:
    """Дописать в строки отчёта название и логотип компании из `mydb`.

    Сервис аналитики этого сделать не может и не должен: он о существовании
    `mydb` не знает (см. app/clients/analytics.py), а знал бы — пришлось бы
    держать там копию названий, расходящуюся при каждом переименовании. Поэтому
    join живёт здесь, где обе стороны видны: id из отчёта, имя и логотип из БД.

    `company_name` в строках при этом НЕ трогается. Там лежит slug из
    трекинговой ссылки («Бобус» → `bobus`) — то, что реально приехало в
    постбэке, и подменять его сегодняшним названием значило бы стереть
    единственный след того, по какой ссылке пришла установка. Настоящее
    название и логотип приезжают рядом, отдельным объектом `company`.

    `company: null` означает ровно «компанию по этому id не нашли» — её удалили
    или id в ссылке был чужой. Клиент в этом случае показывает slug, а не
    выдумывает название.

    Сбой БД отчёт не роняет: подписи — украшение, числа установок важнее, и
    отдать их без имён честнее, чем не отдать вовсе.
    """
    ids = {
        row["company_id"]
        for key in ("by_company", "rows")
        for row in report.get(key) or []
        if row.get("company_id")
    }
    if not ids:
        return

    try:
        records = await repo.get_brief_by_ids(sorted(ids))
    except Exception as e:  # noqa: BLE001 — см. докстринг: отчёт важнее подписей
        logger.error("не удалось получить компании для отчёта установок: %r", e)
        return

    known = {
        r["id"]: {
            "id": r["id"],
            "name": r["name"],
            "logo": r["logo"],
            "logo_thumbnail": r["logo_thumbnail"],
        }
        for r in records
    }
    for key in ("by_company", "rows"):
        for row in report.get(key) or []:
            row["company"] = known.get(row.get("company_id"))


@router.get(
    "/admin/analytics/installs",
    summary="Установки приложения по компаниям (postback AppMetrica)",
    description=(
        "Сводка за период: сколько установок пришло и от какой компании. "
        "`with_rows=true` добавляет сами строки с device_id (страницами). "
        "Данные живут в БД сервиса аналитики — ручка ходит в его внутренний API "
        "и дописывает к строкам название с логотипом компании из `mydb`."
    ),
)
async def list_installs(
    _: AdminUserDep,
    date_from: Annotated[str, Query(description="YYYY-MM-DD, включительно")],
    date_to: Annotated[str, Query(description="YYYY-MM-DD, включительно")],
    company_id: Annotated[
        list[int] | None, Query(description="Фильтр по компаниям; пусто — все")
    ] = None,
    with_rows: Annotated[bool, Query(description="Отдать сырые строки")] = False,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    """Прокси к отчёту аналитики, дополненный подписями компаний.

    Прав по компаниям здесь не проверяется, потому что ручка админская: у
    кабинета компании собственного блока установок нет, а был бы — ему пришлось
    бы, как и остальным отчётам, передавать список своих id явно (внутренний API
    аналитики о владельцах не знает и знать не может).
    """
    report = await analytics_client.installs(
        date_from=date_from,
        date_to=date_to,
        company_ids=company_id or [],
        with_rows=with_rows,
        limit=limit,
        offset=offset,
    )
    # Один запрос в mydb на весь ответ, а не по строке: компаний в отчёте
    # десятки, а строк — до тысячи, и та же компания повторяется в каждой.
    await _attach_companies(report, CompanyRepository(pool))
    return report
