"""Сторож баланса Yandex Cloud: push в ntfy, когда денег осталось мало.

Дашборд показывает баланс тому, кто на него смотрит; сторож нужен на тот
случай, когда не смотрит никто. Порог один на оба места —
`YANDEX_CLOUD_BALANCE_WARN_RUB`.

**Память о сказанном лежит в Redis, а не в процессе.** api-server
перезапускается на каждый деплой, и счётчик в памяти слал бы push после
каждого из них, пока баланс не пополнят. Ключ живёт сутки: пока денег мало,
напоминание приходит раз в день. Баланс вернулся выше порога — ключ
стирается, и следующее падение сообщит о себе сразу, а не через сутки.
Redis недоступен — `set_nx` отвечает «можно» (fail-open): лишний push дешевле
пропущенного.
"""
from __future__ import annotations

from app.clients import ntfy, yandex_cloud
from app.config import settings
from app.redis import SafeRedis
from app.utils.logging import get_logger

logger = get_logger("services.yandex_cloud_balance")

_ALERT_KEY = "yandex_cloud:balance:alerted"
_ALERT_REPEAT_SECONDS = 86400


def _rub(value: float) -> str:
    """«257,20», а круглое — без копеек: «50»."""
    return f"{value:.2f}".removesuffix(".00").replace(".", ",")


async def check_once(redis: SafeRedis) -> yandex_cloud.BillingBalance | None:
    """Один заход: прочитать баланс и сообщить, если он ниже порога.

    Исключений не бросает. Отказ облака — строка в лог и `None`, без push'а:
    «не смогли спросить» не значит «денег нет», а о нехватке роли или ключа
    говорит дашборд, где на это смотрят глазами.
    """
    try:
        account = await yandex_cloud.fetch_billing_balance()
    except yandex_cloud.YandexCloudError as e:
        logger.warning(f"Баланс Yandex Cloud не прочитан: {e}")
        return None

    threshold = settings.YANDEX_CLOUD_BALANCE_WARN_RUB
    if account.balance >= threshold:
        await redis.delete(_ALERT_KEY)
        return account

    if not await redis.set_nx(_ALERT_KEY, "1", ex=_ALERT_REPEAT_SECONDS):
        return account

    logger.error(f"Баланс Yandex Cloud ниже порога | balance={account.balance} threshold={threshold}")
    ntfy.notify(
        f"Yandex Cloud: баланс меньше {_rub(threshold)} ₽",
        f"На счёте {_rub(account.balance)} ₽.\n"
        "Когда деньги кончатся, облако приостановит аккаунт: фото и видео "
        "перестанут открываться на сайте и в приложении.",
        tags="rotating_light",
        priority="high",
    )
    return account
