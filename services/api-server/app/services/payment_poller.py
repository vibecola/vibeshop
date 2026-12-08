import asyncio
from collections.abc import Mapping

from app.clients.payment_gateway import PaymentClient, PaymentOrderStatus
from app.clients.payment_registry import build_payment_clients
from app.config import settings
from app.repositories.payments import PaymentsRepository
from app.utils.logging import get_logger

logger = get_logger("services.payment_poller")

_POLL_BATCH = 100
_POLL_CONCURRENCY = 10


def _amount_matches(payment: dict, status: PaymentOrderStatus) -> bool:
    """Совпадает ли проведённая банком сумма с суммой платежа.

    Провайдер может не вернуть сумму (Альфа отдаёт её не во всех ответах) —
    тогда сверять нечего и мы доверяем статусу, как и раньше. Если сумма есть
    и она другая — зачислять нельзя: при двухстадийной схеме частичное
    подтверждение приходит как CONFIRMED с меньшей суммой, и слепое зачисление
    выдало бы баланс за неоплаченную часть.
    """
    expected = payment.get("amount")
    actual = getattr(status, "paid_amount", None)
    if actual is None or expected is None or actual == expected:
        return True
    logger.error(
        f"❗ Платёж {payment['id']}: банк провёл {actual} коп., "
        f"в БД {expected} коп. Баланс не зачислен, нужен ручной разбор."
    )
    return False


async def poll_pending_payments_once(
    repo: PaymentsRepository,
    clients: Mapping[str, PaymentClient],
    *,
    interval_seconds: int,
    batch: int,
) -> None:
    rows = await repo.list_pending_for_polling(
        older_than_seconds=interval_seconds, limit=batch
    )
    if not rows:
        return

    sem = asyncio.Semaphore(_POLL_CONCURRENCY)

    async def _process(p: dict) -> None:
        async with sem:
            try:
                # Строки старше миграции 131 могут не иметь provider —
                # берём PAYMENT_LEGACY_PROVIDER из конфига или первого клиента.
                provider = (
                    p.get("provider")
                    or settings.PAYMENT_LEGACY_PROVIDER
                    or next(iter(clients), "")
                )
                client = clients.get(provider)
                if client is None:
                    logger.warning(
                        f"⚠️ Платёж {p['id']}: нет клиента для провайдера {provider!r}"
                    )
                    return
                status = await client.get_order_status(p["provider_payment_id"])
                if status.is_not_found:
                    # Шлюз не знает такого заказа: рассинхрон нашей БД и
                    # эквайринга (сменили терминал/учётку, дамп БД из другого
                    # окружения). Опрос никогда не сойдётся сам — нужен разбор.
                    # Статус не меняем: о деньгах это ничего не говорит.
                    logger.error(
                        f"❗ Платёж {p['id']}: заказ {p['provider_payment_id']} "
                        f"не найден у провайдера {provider!r} "
                        f"({status.error_code}: {status.error}). "
                        f"Опрос бесполезен, нужен ручной разбор."
                    )
                    await repo.mark_gateway_error(p["id"], status.error)
                    return
                if status.is_gateway_error:
                    # Прочие ошибки шлюза считаем временными: пишем и пробуем
                    # снова на следующем тике.
                    logger.warning(
                        f"⚠️ Платёж {p['id']}: шлюз {provider!r} вернул ошибку "
                        f"({status.error_code}: {status.error})"
                    )
                    await repo.mark_gateway_error(p["id"], status.error)
                    return
                if status.is_paid:
                    if not _amount_matches(p, status):
                        # Платёж остаётся pending: деньги у банка есть, но
                        # сколько именно — расходится с нашей строкой. Списать
                        # в failed нельзя (деньги реальны), зачислить свою
                        # сумму — тоже. Разбор ручной.
                        await repo.touch_polled_at(p["id"])
                        return
                    await repo.confirm_topup(payment_id=p["id"])
                elif status.is_expired:
                    await repo.mark_expired(p["id"])
                elif status.is_declined:
                    await repo.mark_failed(p["id"], status.error)
                else:
                    await repo.touch_polled_at(p["id"])
            except Exception as e:
                logger.warning(f"⚠️ Ошибка опроса платежа {p['id']}: {e}")

    # Опрашиваем партию параллельно (но не более _POLL_CONCURRENCY одновременно),
    # чтобы один зависший платёж не блокировал остальные.
    await asyncio.gather(*(_process(p) for p in rows))


async def payment_poller_loop(pool) -> None:
    """Фоновый цикл опроса статусов платежей (запускается в lifespan)."""
    interval = settings.PAYMENT_POLL_INTERVAL_SECONDS
    repo = PaymentsRepository(pool)
    clients = build_payment_clients()
    while True:
        await asyncio.sleep(interval)
        try:
            await poll_pending_payments_once(
                repo, clients, interval_seconds=interval, batch=_POLL_BATCH
            )
        except Exception as e:
            logger.warning(f"⚠️ Ошибка тика поллера платежей: {e}")
