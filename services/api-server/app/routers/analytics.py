"""Роутер приёма событий аналитики.

Принимает события от клиентского приложения и публикует их в Redis Streams,
откуда их разбирает analytics-воркер. Это ПОЛОВИНА конвейера — только приём;
чтение отчётов живёт отдельно (`routers/company_analytics.py`) и ходит в сервис
аналитики по HTTP, потому что считает их он, а не эти ручки.

Пять эндпоинтов:
  * `/track` — одно событие взаимодействия с сущностью (просмотр карточки,
    клик по контактам, избранное, корзина, шеринг). `share` — единственное
    действие без ограничения по entity_type: поделиться можно чем угодно,
    включая video_post (единственное место, где этот тип вообще попадает
    в /track — открытие карточки видео здесь не разрешено, см.
    `_ACTION_ENTITY_ALLOWLIST`). Просмотр статьи (`entity_type`
    `article`) шлёт приложение отсюда же, а не api-server из `GET /articles/{ref}`:
    у события должны быть `device_id` и `source`, которых у серверного чтения нет
    (по `device_id` считаются уникальные читатели, и он же понадобится глубине
    дочитывания). Веб-фронт события аналитики не шлёт вовсе, так что серверная
    публикация всё равно не дала бы «читателей отовсюду» — только событие без
    зрителя;
  * `/video-views` — батч сессий видео-просмотра. Отдельная ручка, а не
    `action` в `/track`: у видео просмотр это не факт открытия, а досмотр
    (длительность, повторные проходы, порог), и решение «засчитывать ли» принимается
    здесь же — см. app/services/video_views.py;
  * `/impressions` — батч показов карточек («объект появился на экране»).
    Тоже отдельная ручка, но по обратной причине: показ настолько дешёвый и
    частый, что одиночная отправка утопила бы `/track` — за один пролёт по
    ленте зритель видит десятки объектов. Клиент копит их локально и шлёт по
    одной строке на объект со счётчиком появлений внутри; см.
    app/services/impressions.py;
  * `/article-reads` — батч сессий чтения статьи. Отдельно от `article` `view`
    (тот считает открытия): здесь величина другая — сколько текста прочитано и
    за сколько времени. Долю прочитанного считает сервер по карте длины статьи,
    клиент шлёт только номер самого дальнего блока; см.
    app/services/article_reads.py;
  * `/checkout` — воронка оформления заказа. Собирает ровно то, чего нет в
    `orders.orders`: откуда человек пришёл к оформлению и сколько оформлений НЕ
    стало заказами (строки заказа при отказе не существует вовсе). Сумму и
    состав заказа сервер добирает по `order_id` из БД, а не принимает от
    клиента; см. app/services/checkout_events.py.

Ручки `/app` (запуск, конец сессии, открытие экрана) здесь НЕТ и не будет:
аудиторные метрики — DAU/MAU, длина сессии, посещаемость экранов, удержание
когорт — закрывает AppMetrica, уже встроенная в приложение. Строить рядом второй
счётчик тех же чисел незачем; связывать аудиторию с нашими объектами эти
события всё равно не позволяли. Схема аналитики следы этого решения хранит:
`entity_type` `app`/`screen` и действия `app_open`/`session_end`/`screen_view`
разрешены миграцией 015 и остаются незанятыми — миграции forward-only, а
разрешённое, но неиспользуемое значение ничего не стоит. Присутствие и сессии
при этом считаются — по самим запросам приложения, не по событиям: см.
services/app_activity.py и docs/app-presence.md. Ручки приёма зовут тот же
`touch` с device_id из тела (`_touch_presence`), потому что событие с
device_id внутри — это тоже «устройство живо в эту минуту».

Сквозные свойства, которые едут ЗАГОЛОВКАМИ во всех пяти ручках
(`app/utils/client_meta.py`): `X-App-Version`, `X-Platform`, `X-City-Id`,
`X-Load-Test`, `X-AppMetrica-Device-Id`. Они описывают приложение, а не
событие, и повторять их в каждом из двухсот объектов батча незачем. Платформа
и город нормализуются по закрытым спискам — они стали измерениями вечного
агрегата `breakdown_daily` (миграция 018), и произвольная строка заводила бы
там по строке на событие; версия
измерением не стала и живёт только в сырье, потому что её мощность закрыть
нечем. `X-Load-Test` (k6) уезжает как attributes.is_load_test — сырьё
сохраняется, но analytics-воркер не учитывает такие события в дневных
агрегатах.

Защита:
  * HMAC-подпись (`X-Timestamp` + `X-Signature`) — подтверждает, что запрос
    пришёл из приложения, а не из перехваченного трафика (http-toolkit и т.п.);
  * сессия опциональна: если пользователь авторизован, к событию добавляется
    `user_id` из сессии;
  * `source` нормализуется по закрытому списку во ВСЕХ ручках
    (`models/analytics_sources.py`). Он входит в первичный ключ `action_daily`,
    которая хранится вечно и читается кабинетом: произвольная строка от клиента
    заводила бы там по строке на событие. Незнакомое значение событие не
    выбрасывает — едет как `other`, оригинал сохраняется в `attributes.source_raw`.
"""
from __future__ import annotations

import json
import time
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.config import settings
from app.database import get_db_pool
from app.models import analytics_details
from app.models.analytics_sources import normalize as normalize_source
from app.models.article_reads import ArticleReadBatch
from app.models.checkout_events import CheckoutEventBatch
from app.models.impressions import ImpressionBatch
from app.models.video_views import VideoViewBatch
from app.redis import SafeRedis, get_redis
from app.routers.oauth import get_mobile_session_optional
from app.services import app_activity
from app.services.article_reads import ArticleReadTracker
from app.services.checkout_events import CheckoutTracker
from app.services.impressions import ImpressionTracker
from app.services.video_views import VideoViewTracker
from app.utils import client_meta, security
from app.utils.hmac_auth import verify_hmac_signature
from app.utils.logging import get_logger
from app.utils.rate_limit import RATE_LIMIT_DEFAULT, limiter

router = APIRouter(prefix="/analytics", tags=["Analytics"])
logger = get_logger("routers.analytics")

# Приблизительная длина стрима после XADD (MAXLEN ~). Совпадает с STREAM_MAXLEN
# воркера: воркер всё равно подрезает, но и продюсер не даёт стриму распухать,
# если воркер лежит.
_STREAM_MAXLEN = 10_000

# Дедуп «добавления в корзину»: одно устройство, один товар — один факт в окне.
#
# Без этого серия тапов по кнопке корзины (в т.ч. сразу после перехода по
# партнёрской ссылке) улетала в action_daily.count как десятки add_to_cart,
# раздувая cart_rate и весь объём в разрезе by_source по source='share'.
# Повторное событие в пределах окна просто не публикуется в стрим — воркер и
# отчёты не трогаем, все числа по корзине становятся «уникальные устройства».
#
# Окно скользящее по суткам: TTL ставится один раз при первом добавлении, так
# что устройство, кладущее товар в разные дни, учтётся по разу в день — как в
# unique_daily. remove_from_cart снимает ключ: уборка из корзины и повторное
# добавление это осмысленное намерение, а не накрутка. События без device_id
# (веб, старые сборки) под дедуп не попадают.
_CART_DEDUP_TTL_SECONDS = 24 * 60 * 60


def _cart_seen_key(device_id: UUID, entity_id: int) -> str:
    return f"analytics:cart:seen:{device_id}:{entity_id}"


EntityType = Literal[
    "product", "company", "specialist", "project", "article", "video_post"
]
Action = Literal[
    "view",
    "contacts_click",
    "favorite_added",
    "favorite_removed",
    "add_to_cart",
    "remove_from_cart",
    "share",
]

# Допустимые entity_type для конкретного action — отсекаем бессмысленные пары
# (клик по контактам у товара, корзина у специалиста и т.п.). Если action нет
# в словаре, допустимы все типы.
#
# favorite_* перечислены явно именно из-за статьи: в избранное её положить
# нельзя (такой функции нет), и без записи здесь событие о том проехало бы в
# аналитику как валидное — молча, потому что отсутствие action в словаре значит
# «разрешено всё». Список — те четыре типа, что были до статей.
#
# view перечислен явно из-за video_post: у видео открытие карточки — не то же
# самое, что просмотр (см. /video-views и его антинакрутку), и `action=view`
# для video_post через /track писал бы в тот же view_daily.views мимо порога
# досмотра и капов. video_post добавлен в EntityType ради `share` — без этой
# записи он тихо стал бы валиден и для `view` тоже, потому что отсутствие
# action в словаре значит «разрешено всё».
#
# share, наоборот, не перечислен: поделиться можно чем угодно — товаром,
# компанией, специалистом, проектом, статьёй, видео, — список типов и так
# совпадает с EntityType целиком, отдельная запись ничего не сузила бы.
_ACTION_ENTITY_ALLOWLIST: dict[str, frozenset[str]] = {
    "view": frozenset({"product", "company", "specialist", "project", "article"}),
    "contacts_click": frozenset({"company", "specialist"}),
    "add_to_cart": frozenset({"product"}),
    "remove_from_cart": frozenset({"product"}),
    "favorite_added": frozenset({"product", "company", "specialist", "project"}),
    "favorite_removed": frozenset({"product", "company", "specialist", "project"}),
}

# action → стрим для не-view событий (entity_type и action едут в payload).
# Один стрим на семейство действий: favorite_added/removed → analytics:favorite.
_ACTION_STREAM: dict[str, str] = {
    "contacts_click": "analytics:contacts_click",
    "favorite_added": "analytics:favorite",
    "favorite_removed": "analytics:favorite",
    "add_to_cart": "analytics:cart",
    "remove_from_cart": "analytics:cart",
    "share": "analytics:share",
}

# Значения attributes — плоские JSON-скаляры. Вложенные объекты/массивы не
# принимаем: attributes хранит факты события (contact_method, related_entity_id
# и т.п.), а не произвольную структуру.
AttrValue = str | int | float | bool | None


class TrackRequest(BaseModel):
    action: Action
    entity_type: EntityType
    entity_id: int
    device_id: UUID | None = None
    # Сквозная точка входа (catalog/search/feed/…). Открытый список; 255 символов
    # с запасом — значения короткие enum-подобные строки.
    source: str | None = Field(default=None, max_length=255)
    # Позиция объекта в выдаче на момент действия, НУМЕРАЦИЯ С ЕДИНИЦЫ.
    #
    # С единицы, а не с нуля, намеренно: в агрегате отсутствие поля неотличимо
    # от нуля (миграция 016), и нулевая нумерация превратила бы «позиции нет» в
    # «первое место» — молча и в пользу того, кто её не шлёт.
    #
    # Без неё «у товара низкий CTR» и «товар показывали сороковым» — один и тот
    # же факт в данных, хотя выводы противоположные. Восстановить задним числом
    # нечем: выдачу строит Typesense на клиенте, и нигде она не сохраняется.
    # Необязательна: у действия вне списка (карточка, пуш, «похожие») позиции
    # нет по смыслу.
    position: int | None = Field(default=None, ge=1, le=10_000)
    # Специфика action: для contacts_click — contact_method/contact_action/
    # related_entity_type/related_entity_id; для share — share_channel; для
    # будущих действий — их поля.
    # НЕ дублировать сюда атрибуты сущности, выводимые по entity_id.
    #
    # Значения полей из `analytics_details.DETAIL_FIELDS` приводятся к закрытым
    # спискам: они уезжают в ключ вечного агрегата breakdown_daily, и
    # произвольная строка заводила бы там по строке на событие.
    attributes: dict[str, AttrValue] | None = None


def _stream_and_fields(
    body: TrackRequest,
    user_id: int | None,
    client: dict[str, str] | None = None,
    account_id: int | None = None,
) -> tuple[str, dict[str, str]]:
    """Определяет целевой стрим и поля события по action.

    view  → analytics:<entity_type>_view (entity_type зашит в имя стрима);
    иначе → analytics:<contacts_click|favorite|cart> (entity_type и action
            едут полями payload).

    `client` — свойства приложения из заголовков (app/utils/client_meta.py).
    Они домешиваются в attributes ПОСЛЕ полей клиента: значение из заголовка
    ближе к транспорту и должно побеждать одноимённое поле тела.
    """
    fields: dict[str, str] = {
        "entity_id": str(body.entity_id),
        "ts": str(int(time.time() * 1000)),
    }
    if body.device_id is not None:
        fields["device_id"] = str(body.device_id)
    if user_id is not None:
        fields["user_id"] = str(user_id)

    # source входит в первичный ключ action_daily, а та живёт вечно: приняв
    # произвольную строку, мы дали бы клиенту заводить в ней по строке на
    # событие. Незнакомое значение не теряет событие — оно едет как `other`, а
    # исходное сохраняется в сырье (см. models/analytics_sources.py).
    source, source_raw = normalize_source(body.source)
    if source:
        fields["source"] = source

    # Детали (contact_method, share_channel, …) приводятся к закрытым спискам
    # ДО домешивания заголовков: те уже нормализованы в client_meta, а повторный
    # проход по ним ничего не изменил бы, кроме лишних предупреждений в логе.
    attributes = {**analytics_details.apply(body.attributes or {}), **(client or {})}
    if source_raw:
        attributes["source_raw"] = source_raw
    if body.position is not None:
        attributes["position"] = body.position
    if account_id is not None:
        # Мобильный аккаунт — в attributes, а не в колонку user_id: там лежат id
        # из mydb, а это другая последовательность из customer.oauth_accounts.
        # В одной колонке они склеились бы в одного несуществующего человека и
        # испортили COUNT(DISTINCT) — то самое, из-за чего у мобильного трафика
        # уникальные пользователи всегда были нулевыми (миграция 019).
        attributes["account_id"] = account_id
    if attributes:
        fields["attributes"] = json.dumps(attributes, ensure_ascii=False)

    if body.action == "view":
        return f"analytics:{body.entity_type}_view", fields

    # Не-view: action и entity_type не выводятся из имени стрима — кладём в payload.
    fields["action"] = body.action
    fields["entity_type"] = body.entity_type
    return _ACTION_STREAM[body.action], fields



def _touch_presence(
    request: Request,
    redis: SafeRedis,
    device_ids,
    mobile_session: dict | None,
) -> None:
    """Отметить устройства батча живыми (services/app_activity).

    Приём аналитики — второй источник присутствия рядом с заголовком
    `X-Device-Id` в middleware: старые сборки шлют заголовок не везде, а
    событие с device_id внутри — это тоже «устройство живо в эту минуту».
    Повтор внутри минуты гасится тем же ключом, лишней записи не будет.
    """
    account_id = mobile_session.get("oauth_account_id") if mobile_session else None
    meta = client_meta.read(request)
    for device_id in {str(d) for d in device_ids if d is not None}:
        app_activity.schedule_touch(redis, device_id=device_id, account_id=account_id, meta=meta)


@router.post(
    "/track",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Трекинг события аналитики (просмотр, клик по контактам, шеринг)",
    description=(
        "Публикует событие в Redis Stream для analytics-воркера. "
        "Требует HMAC-подпись (X-Timestamp + X-Signature). "
        "Если запрос несёт сессию авторизованного пользователя, к событию "
        "добавляется user_id."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def track(
    request: Request,
    body: TrackRequest,
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(verify_hmac_signature),
    current_user: dict | None = Depends(security.get_current_user_optional),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
) -> None:
    allowed_entities = _ACTION_ENTITY_ALLOWLIST.get(body.action)
    if allowed_entities is not None and body.entity_type not in allowed_entities:
        # Не ошибка клиента в строгом смысле, но событие бессмысленно — отбрасываем.
        logger.warning(
            "action=%s для неподдерживаемого entity_type=%s — пропуск",
            body.action,
            body.entity_type,
        )
        return

    # Дедуп корзины: см. _CART_DEDUP_TTL_SECONDS. entity_type здесь уже
    # проверен allowlist'ом выше (add_to_cart/remove_from_cart — только product).
    if body.device_id is not None and body.action in (
        "add_to_cart",
        "remove_from_cart",
    ):
        seen_key = _cart_seen_key(body.device_id, body.entity_id)
        if body.action == "remove_from_cart":
            # Ключ снимаем, но само событие публикуем как обычно — remove_from_cart
            # это факт, который нужен отчётам.
            await redis.delete(seen_key)
        else:
            first = await redis.set_nx(seen_key, "1", ex=_CART_DEDUP_TTL_SECONDS)
            if not first:
                logger.debug(
                    "track: повтор add_to_cart в окне — пропуск, device=%s product=%d",
                    body.device_id,
                    body.entity_id,
                )
                return

    user_id = current_user["id"] if current_user else None
    stream, fields = _stream_and_fields(
        body,
        user_id,
        client_meta.read(request),
        # Мобильный аккаунт — единственный способ посчитать уникальных
        # ЗАРЕГИСТРИРОВАННЫХ зрителей приложения: user_id в этом потоке почти
        # всегда пуст (это id веб-кабинета из mydb).
        account_id=mobile_session.get("oauth_account_id") if mobile_session else None,
    )

    await redis.xadd(stream, fields, maxlen=_STREAM_MAXLEN)
    _touch_presence(request, redis, [body.device_id], mobile_session)
    logger.debug(
        "track: action=%s entity=%s/%d user=%s",
        body.action,
        body.entity_type,
        body.entity_id,
        user_id if user_id is not None else "anon",
    )


@router.post(
    "/video-views",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Батч досмотренных сессий видео-просмотра",
    description=(
        "Приложение копит сессии просмотра и шлёт их пачкой (раз в 30 секунд, "
        "при накоплении 10 штук и обязательно при уходе в фон). Требует "
        "HMAC-подпись и device_id в каждой сессии. Авторизация опциональна и "
        "влияет только на вес события в ранжировании ленты, не на право его "
        "отправить; длительность ролика сервер берёт из БД, клиент её не шлёт."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def track_video_views(
    request: Request,
    body: VideoViewBatch,
    redis: SafeRedis = Depends(get_redis),
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(verify_hmac_signature),
    current_user: dict | None = Depends(security.get_current_user_optional),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
) -> None:
    """Принимает батч и возвращает 202 с пустым телом.

    202, а не 200 с отчётом: клиенту нечего делать с результатом (повторять
    отправку он не должен — за дедупликацию отвечает view_id), а обещать
    «принято и посчитано» нельзя — событие ещё не дошло до воркера.

    Приём синхронный, без промежуточной очереди в самом api-server: это один
    пайплайн в Redis плюс XADD, десятки миллисекунд. Очередь перед стримом
    была бы ещё одним местом, где события теряются, ради экономии, которой
    при таком объёме нет.
    """
    if len(body.sessions) > settings.VIDEO_VIEW_MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Слишком большой батч: максимум "
                f"{settings.VIDEO_VIEW_MAX_BATCH_SIZE} сессий"
            ),
        )

    _touch_presence(request, redis, (sess.device_id for sess in body.sessions), mobile_session)
    tracker = VideoViewTracker(redis, pool)
    await tracker.track(
        body.sessions,
        user_id=current_user["id"] if current_user else None,
        account_id=mobile_session.get("oauth_account_id") if mobile_session else None,
        # Реальный адрес клиента: ProxyHeadersMiddleware уже разобрал
        # X-Forwarded-For (доверенный диапазон 172.16.0.0/12). Целиком нужен
        # только капу по адресу, в событие едет лишь подсеть.
        ip=request.client.host if request.client else None,
        # Заголовками, а не полями батча: это свойства клиента, а не сессии
        # просмотра, и повторять их в каждом из пятидесяти объектов незачем.
        # Все необязательны — старые сборки их не шлют.
        client=client_meta.read(request),
    )


@router.post(
    "/impressions",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Батч показов карточек на экране",
    description=(
        "Приложение копит показы локально и шлёт их пачкой (раз в 30 секунд, "
        "при накоплении ~20 объектов и обязательно при уходе в фон). Одна "
        "строка — один объект за период накопления: повторные появления "
        "свёрнуты в count, время на экране просуммировано в visible_ms. "
        "Требует HMAC-подпись и device_id на пачку. Авторизация опциональна и "
        "добавляет к событию user_id."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def track_impressions(
    request: Request,
    body: ImpressionBatch,
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(verify_hmac_signature),
    current_user: dict | None = Depends(security.get_current_user_optional),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
) -> None:
    """Принимает батч и возвращает 202 с пустым телом.

    202 по той же причине, что у `/video-views`: обещать «посчитано» нельзя,
    событие ещё не дошло до воркера, а повторять отправку клиент не должен —
    за дедупликацию ретраев отвечает event_id.

    Ни БД, ни состояния зрителя здесь нет: у показа нет антинакрутки (он
    знаменатель CTR, накрутка вредит накрутчику) и нет ничего, что пришлось бы
    спрашивать у БД. Вся ручка — валидация плюс один пайплайн XADD.
    """
    if len(body.items) > settings.IMPRESSION_MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Слишком большой батч: максимум "
                f"{settings.IMPRESSION_MAX_BATCH_SIZE} объектов"
            ),
        )

    _touch_presence(request, redis, [body.device_id], mobile_session)
    tracker = ImpressionTracker(redis)
    await tracker.track(
        body,
        user_id=current_user["id"] if current_user else None,
        account_id=mobile_session.get("oauth_account_id") if mobile_session else None,
        client=client_meta.read(request),
    )


@router.post(
    "/article-reads",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Батч сессий чтения статьи (глубина дочитывания)",
    description=(
        "Одна сессия — одно открытие статьи, отправляется после ухода с "
        "экрана. Клиент шлёт активное время (только передний план) и номер "
        "самого дальнего увиденного блока; долю прочитанного текста считает "
        "сервер по карте длины статьи — принимать её от клиента значило бы "
        "проверять клиента им же самим. Требует HMAC-подпись и device_id на "
        "пачку."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def track_article_reads(
    request: Request,
    body: ArticleReadBatch,
    redis: SafeRedis = Depends(get_redis),
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(verify_hmac_signature),
    current_user: dict | None = Depends(security.get_current_user_optional),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
) -> None:
    """Принимает батч и возвращает 202 с пустым телом — как и остальные ручки.

    Обещать «посчитано» нельзя: событие ещё не дошло до воркера, а глубина,
    посчитанная здесь, замораживается в строке — правка статьи задним числом
    старые сессии не пересчитывает, и это правильно: читали старый текст.
    """
    if len(body.sessions) > settings.ARTICLE_READ_MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Слишком большой батч: максимум "
                f"{settings.ARTICLE_READ_MAX_BATCH_SIZE} сессий"
            ),
        )

    _touch_presence(request, redis, [body.device_id], mobile_session)
    tracker = ArticleReadTracker(redis, pool)
    await tracker.track(
        body,
        user_id=current_user["id"] if current_user else None,
        account_id=mobile_session.get("oauth_account_id") if mobile_session else None,
        client=client_meta.read(request),
    )


@router.post(
    "/checkout",
    status_code=status.HTTP_202_ACCEPTED,
    summary="События воронки оформления заказа",
    description=(
        "checkout_started (начали оформление у компании) и order_created "
        "(заказ создан). Сумму и состав заказа клиент не шлёт — сервер "
        "добирает их по order_id из orders.orders, которая остаётся "
        "единственным источником истины по деньгам. Требует HMAC-подпись; "
        "order_created дополнительно требует сессию покупателя — событие "
        "принимается только на СВОЙ заказ."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def track_checkout(
    request: Request,
    body: CheckoutEventBatch,
    redis: SafeRedis = Depends(get_redis),
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(verify_hmac_signature),
    current_user: dict | None = Depends(security.get_current_user_optional),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
) -> None:
    """Принимает батч и возвращает 202 с пустым телом.

    Смысл ручки — то, чего нет в orders.orders: откуда человек пришёл к
    оформлению и сколько оформлений НЕ стало заказами. Числа заказов и выручки
    из аналитики витриной не являются и с БД заказов сходиться не обязаны:
    аналитика не видит ни отмен, ни возвратов, ни правок менеджером.
    """
    if len(body.events) > settings.CHECKOUT_MAX_BATCH_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Слишком большой батч: максимум "
                f"{settings.CHECKOUT_MAX_BATCH_SIZE} событий"
            ),
        )

    _touch_presence(request, redis, [body.device_id], mobile_session)
    tracker = CheckoutTracker(redis, pool)
    await tracker.track(
        body,
        user_id=current_user["id"] if current_user else None,
        account_id=mobile_session.get("oauth_account_id") if mobile_session else None,
        client=client_meta.read(request),
    )
