"""Приём показов карточек: валидация батча и публикация в стрим аналитики.

Показ — «объект появился на экране» (см. app/models/impressions.py). Сервис
намеренно тонкий, и это главное его отличие от video_views.py: там живёт вся
антинакрутка, здесь её нет вовсе.

Причина — показ это ЗНАМЕНАТЕЛЬ метрики. CTR = views / card_impressions, и
накрутивший себе показы ухудшает собственное число. Тратить на такую метрику
Redis-состояние зрителя, часовые капы и веса означало бы платить за защиту от
атаки, которая вредит атакующему. Поэтому counted/weight/engagement у этих
событий остаются дефолтными, а вся работа ручки — отсеять заведомо негодные
строки и положить остальное в стрим одним пайплайном.

Существование entity_id здесь тоже НЕ проверяется, в отличие от видео. У видео
проверка была побочным эффектом главного: длительность нужна для порога, и раз
уж мы за ней ходим, несуществующий id отсекается заодно. Здесь ходить не за чем
— показу не нужно ничего из БД, — а перебирать шесть таблиц ради двухсот id на
самом горячем эндпоинте значило бы завести фан-аут в БД там, где его сейчас
нет. Событие про несуществующий объект даст строку в агрегате, которую никто
никогда не прочитает: читают по id, который показывают.

Один стрим на все entity_type: пачка приходит из ленты, где типы перемешаны, и
раскладывать её по шести стримам значило бы шесть XADD вместо одного и одну
пачку, размазанную по шести consumer-группам.
"""
import json
import time

from app.config import settings
from app.models.analytics_sources import normalize as normalize_source
from app.models.impressions import ImpressionBatch, ImpressionItem
from app.redis import SafeRedis
from app.utils.logging import get_logger

logger = get_logger("services.impressions")

_STREAM = "analytics:impression"
# Совпадает с STREAM_MAXLEN воркера: тот всё равно подрезает, но и продюсер не
# даёт стриму распухнуть, пока воркер лежит.
_STREAM_MAXLEN = 10_000

# Запас на расхождение часов клиента и сервера. Время показа берётся у клиента
# (пачка могла пролежать в офлайн-очереди, и now() приписал бы вчерашние показы
# сегодняшнему дню), а часы на телефоне бывают убеганы вперёд. Показ «из
# будущего» дальше этого запаса подтягивается к now: день считается по
# occurred_at, и такая строка иначе легла бы в завтрашний агрегат, где её никто
# не найдёт.
_CLOCK_SKEW_SECONDS = 300


class ImpressionTracker:
    """Валидирует батч показов и публикует его в стрим."""

    def __init__(self, redis: SafeRedis) -> None:
        self.redis = redis

    async def track(
        self,
        batch: ImpressionBatch,
        *,
        user_id: int | None,
        account_id: int | None = None,
        client: dict[str, str] | None = None,
    ) -> dict[str, int]:
        """Принимает батч; возвращает счётчики для лога (не для клиента).

        `client` — свойства приложения из заголовков (app/utils/client_meta.py):
        одни на всю пачку, поэтому приезжают заголовками, а не полем в каждом
        из двухсот объектов.

        `account_id` — мобильный аккаунт. Едет в attributes каждой строки: по
        нему считаются уникальные ЗАРЕГИСТРИРОВАННЫЕ зрители (миграция 019), а в
        колонку user_id его класть нельзя — там id из другой последовательности.
        """
        now_ms = int(time.time() * 1000)
        records = [
            self._to_fields(
                item, batch, user_id=user_id, account_id=account_id,
                now_ms=now_ms, client=client,
            )
            for item in batch.items
            if self._is_plausible(item, now_ms=now_ms)
        ]
        stored = await self.redis.xadd_many(
            _STREAM, records, maxlen=_STREAM_MAXLEN
        )

        dropped = len(batch.items) - len(records)
        if dropped:
            logger.debug(
                "impressions | received=%d dropped=%d", len(batch.items), dropped
            )
        return {"received": len(batch.items), "stored": stored}

    def _is_plausible(self, item: ImpressionItem, *, now_ms: int) -> bool:
        """Отсев заведомо негодных строк. Единственное место, где показ теряется.

        1. Слишком старый показ. Офлайн-очередь клиента ограничена сутками —
           досылать статистику неделю спустя незачем, а день, в который такая
           строка попадёт, всё равно уже отчитан.
        2. visible_ms меньше клиентского порога видимости. Клиент не должен был
           считать это показом вовсе; расхождение означает либо ошибку в
           накопителе, либо не наше приложение. Порог сравнивается с суммой за
           ВСЕ появления, а не умножается на count: пороги на клиенте и сервере
           могут разъехаться на релиз, и жёсткое count × порог выкосило бы живые
           пачки при первом же изменении правила на клиенте.
        """
        age_ms = now_ms - int(item.occurred_at.timestamp() * 1000)
        if age_ms > settings.IMPRESSION_MAX_AGE_SECONDS * 1000:
            return False
        return item.visible_ms >= settings.IMPRESSION_MIN_VISIBLE_MS

    def _to_fields(
        self,
        item: ImpressionItem,
        batch: ImpressionBatch,
        *,
        user_id: int | None,
        now_ms: int,
        account_id: int | None = None,
        client: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Строка события для стрима. Все значения — строки, как требует XADD."""
        occurred_ms = int(item.occurred_at.timestamp() * 1000)
        # Часы клиента убежали вперёд — подтягиваем к серверному времени, но
        # только за пределами запаса: мелкое расхождение безвредно, а день
        # считается по этому полю.
        occurred_ms = min(occurred_ms, now_ms + _CLOCK_SKEW_SECONDS * 1000)

        # source входит в первичный ключ action_daily — произвольная строка
        # завела бы там по строке на событие (models/analytics_sources.py).
        source, source_raw = normalize_source(item.source)
        attributes: dict = {
            "count": item.count,
            "visible_ms": item.visible_ms,
            **(client or {}),
        }
        if source_raw:
            attributes["source_raw"] = source_raw
        if item.position is not None:
            # Позиция в выдаче: из неё в дневном агрегате складывается средняя
            # (миграция 016). Нумерация с единицы — ноль там означает «позиции
            # не прислали».
            attributes["position"] = item.position
        if account_id is not None:
            attributes["account_id"] = account_id

        fields: dict[str, str] = {
            "event_id": str(item.event_id),
            "entity_type": item.entity_type,
            "entity_id": str(item.entity_id),
            "action": "impression",
            "ts": str(occurred_ms),
            "device_id": str(batch.device_id),
            # count и visible_ms — в attributes, а не колонками: правило
            # миграции 003. В дневном агрегате они всё равно суммируются в
            # card_impressions/card_visible_ms, потому что там сумма нужна на
            # каждом чтении.
            "attributes": json.dumps(attributes, ensure_ascii=False),
        }
        if user_id is not None:
            fields["user_id"] = str(user_id)
        if source:
            fields["source"] = source
        return fields
