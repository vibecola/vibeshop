"""Приём событий воронки оформления заказа.

Здесь закрывается место, где аналитика обрывалась: ниже `add_to_cart` не было
ничего, и «какая поверхность приводит покупателей, а не смотрителей» не
считалось — `source` есть у события, а у строки заказа его нет и быть не может.

Что сервис НЕ делает: не переносит заказы в аналитику. Сколько заказов, на какую
сумму и в каком статусе — на это отвечает `orders.orders`, и она остаётся
единственным источником истины по деньгам. Сюда едет только то, чего в ней нет:
контекст (source, устройство, версия приложения) и НЕудавшиеся попытки — строки
заказа не существует, если оформление бросили.

Сумма и число позиций резолвятся по `order_id` из БД, а не принимаются от
клиента: иначе приложение могло бы рисовать выручку. Тот же приём, что с
длительностью ролика в video_views.py и картой длины статьи в article_reads.py.

Заодно это единственная проверка того, что заказ существует И принадлежит
отправителю: FK между `orders` и БД аналитики нет и быть не может, а без
проверки владельца ручка стала бы способом писать события на чужие заказы.
"""
import json
import time

import asyncpg

from app.config import settings
from app.models.analytics_sources import normalize as normalize_source
from app.models.checkout_events import CheckoutEvent, CheckoutEventBatch
from app.redis import SafeRedis
from app.utils.logging import get_logger

logger = get_logger("services.checkout_events")

_STREAM = "analytics:checkout"
_STREAM_MAXLEN = 10_000

# Копейки, а не рубли: в mydb суммы NUMERIC(14,2), а в attributes JSONB дробное
# значение хранилось бы как float — с ним «сумма по источникам» накапливала бы
# погрешность. Целые копейки складываются точно.
_KOPECKS = 100


class CheckoutTracker:
    """Валидирует события оформления, добирает факты заказа и публикует их."""

    def __init__(self, redis: SafeRedis, pool: asyncpg.Pool) -> None:
        self.redis = redis
        self.pool = pool

    async def track(
        self,
        batch: CheckoutEventBatch,
        *,
        user_id: int | None,
        account_id: int | None,
        client: dict[str, str] | None = None,
    ) -> dict[str, int]:
        """Принимает батч; возвращает счётчики для лога (не для клиента).

        `client` — свойства приложения из заголовков (app/utils/client_meta.py).
        """
        now_ms = int(time.time() * 1000)

        order_ids = {
            e.order_id for e in batch.events
            if e.action == "order_created" and e.order_id is not None
        }
        orders = await self._resolve_orders(order_ids, account_id=account_id)

        records: list[dict[str, str]] = []
        for event in batch.events:
            if now_ms - int(event.occurred_at.timestamp() * 1000) > (
                settings.CHECKOUT_EVENT_MAX_AGE_SECONDS * 1000
            ):
                continue

            if event.action == "order_created":
                order = orders.get(event.order_id)
                # Заказа нет, он удалён или принадлежит другому человеку —
                # событие бессмысленно, а не «пока непонятно».
                if order is None:
                    continue
                records.append(
                    self._order_fields(event, batch, order, user_id, account_id, client)
                )
            else:
                records.append(
                    self._checkout_fields(event, batch, user_id, account_id, client)
                )

        stored = await self.redis.xadd_many(_STREAM, records, maxlen=_STREAM_MAXLEN)
        dropped = len(batch.events) - len(records)
        if dropped:
            logger.debug(
                "checkout events | received=%d dropped=%d", len(batch.events), dropped
            )
        return {"received": len(batch.events), "stored": stored}

    async def _resolve_orders(
        self, order_ids: set[int], *, account_id: int | None
    ) -> dict[int, dict]:
        """id → факты заказа. Чужого и несуществующего в словаре нет.

        Фильтр по customer_id обязателен: без него ручка принимала бы события на
        любой order_id, и «выручка по источникам» рисовалась бы перебором чисел.
        Аноним сюда не попадает вовсе — заказ создаёт только авторизованный
        покупатель, и события о нём приходят с той же сессией.

        Не кешируется, в отличие от длительности ролика: заказов на порядки
        меньше, чем просмотров, а сумма у заказа меняется (правки менеджером) —
        кешировать её значило бы фиксировать заведомо неверное число.
        """
        if not order_ids or account_id is None:
            return {}

        rows = await self.pool.fetch(
            """
            SELECT o.id, o.company_id, o.type, o.total_amount,
                   (SELECT count(*) FROM orders.order_items i WHERE i.order_id = o.id)
                       AS items_count
            FROM orders.orders o
            WHERE o.id = ANY($1::bigint[])
              AND o.customer_id = $2
              AND o.deleted_at IS NULL
            """,
            sorted(order_ids),
            account_id,
        )
        found = {r["id"]: dict(r) for r in rows}

        for order_id in order_ids:
            if order_id not in found:
                logger.warning(
                    "checkout events | событие на чужой или несуществующий заказ id=%s",
                    order_id,
                )
        return found

    def _base_fields(
        self,
        event: CheckoutEvent,
        batch: CheckoutEventBatch,
        user_id: int | None,
    ) -> dict[str, str]:
        # entity_type/entity_id проставляет вызывающий: у событий воронки они
        # разные — созданный заказ это заказ, начатое оформление это компания.
        fields = {
            "event_id": str(event.event_id),
            "action": event.action,
            "ts": str(int(event.occurred_at.timestamp() * 1000)),
            "device_id": str(batch.device_id),
        }
        # source входит в первичный ключ action_daily — произвольная строка
        # завела бы там по строке на событие (models/analytics_sources.py).
        # Незнакомое значение больше не роняет событие: потерять созданный
        # заказ из-за поверхности, о которой бэкенд ещё не знает, — худший из
        # возможных обменов, ведь это самый низ воронки.
        source, _raw = normalize_source(event.source)
        if source:
            fields["source"] = source
        if user_id is not None:
            fields["user_id"] = str(user_id)
        return fields

    @staticmethod
    def _source_raw(event: CheckoutEvent) -> str | None:
        """Исходный источник, если он не из списка — чтобы не потерять его совсем."""
        return normalize_source(event.source)[1]

    def _order_fields(
        self,
        event: CheckoutEvent,
        batch: CheckoutEventBatch,
        order: dict,
        user_id: int | None,
        account_id: int | None,
        client: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Созданный заказ: entity — сам заказ, факты добраны из БД."""
        fields = self._base_fields(event, batch, user_id)
        fields["entity_type"] = "order"
        fields["entity_id"] = str(event.order_id)

        total = order.get("total_amount")
        attributes = {
            "company_id": order["company_id"],
            "items_count": order["items_count"],
            "order_type": order["type"],
            # Сумма НА МОМЕНТ ОФОРМЛЕНИЯ: отмен, возвратов и правок менеджером
            # аналитика не видит. При расхождении правильной считается
            # orders.orders — здесь число живёт только ради разреза по source.
            "total_kopecks": int(round(float(total) * _KOPECKS)) if total is not None else None,
            **(client or {}),
        }
        if raw := self._source_raw(event):
            attributes["source_raw"] = raw
        if event.checkout_id is not None:
            attributes["checkout_id"] = str(event.checkout_id)
        if account_id is not None:
            # id мобильного customer — в attributes, а не в колонку user_id:
            # там id из mydb, это другая последовательность.
            attributes["account_id"] = account_id

        fields["attributes"] = json.dumps(attributes, ensure_ascii=False)
        return fields

    def _checkout_fields(
        self,
        event: CheckoutEvent,
        batch: CheckoutEventBatch,
        user_id: int | None,
        account_id: int | None,
        client: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Начатое оформление: заказа ещё нет, entity — компания.

        Корзина в маркетплейсе принадлежит компании (заказ создаётся к одной
        компании), поэтому привязка к ней и даёт нужную дробь: начали оформление
        у компании X столько-то раз, довели столько-то.
        """
        fields = self._base_fields(event, batch, user_id)
        fields["entity_type"] = "company"
        fields["entity_id"] = str(event.company_id)

        attributes: dict = dict(client or {})
        if raw := self._source_raw(event):
            attributes["source_raw"] = raw
        if event.items_count is not None:
            # Со слов клиента: заказа ещё нет, сверить не с чем.
            attributes["items_count"] = event.items_count
        if event.checkout_id is not None:
            attributes["checkout_id"] = str(event.checkout_id)
        if account_id is not None:
            attributes["account_id"] = account_id
        if attributes:
            fields["attributes"] = json.dumps(attributes, ensure_ascii=False)
        return fields
