"""Сторож связи с GPTunnel: работает ли генерация прямо сейчас.

По самим заявкам этого не понять: их 1–15 в день, между ними часы. Поэтому
раз в минуту спрашиваем у провайдера баланс — запрос ничего не стоит, идёт тем
же ключом на тот же хост и ломается от тех же причин, что и создание задачи:
не разрешилось имя, не установилось соединение, отвергнут ключ.

Чего проверка не видит: перегрузку или поломку самой модели при живом API.
Об этом говорит push о сбое генерации (services/photo_generation.py).

**Push — со второй неудачи подряд, в журнал — с первой.** Одиночная моргнувшая
проверка никого не будит, но остаётся строкой: по журналу потом видно, как
часто связь моргает. О восстановлении сообщаем, только если сообщали о сбое.

Последняя проверка лежит в памяти процесса: api-server работает одним
процессом, а после рестарта первый заход случается сразу на старте.
"""
from __future__ import annotations

from datetime import UTC, datetime

from app.clients import gptunnel, ntfy
from app.config import settings
from app.repositories.gptunnel_incidents import GptunnelIncidentsRepository
from app.utils.generation_errors import short_error
from app.utils.logging import get_logger

logger = get_logger("services.gptunnel_health")

RECENT_INCIDENTS = 20

# checked_at / ok / error последней проверки. Пусто — сторож ещё не заходил
# (или выключен на этом стенде).
_last_check: dict = {}


def _duration(seconds: float) -> str:
    """«40 с», «5 мин», «2 ч 10 мин»."""
    total = max(int(seconds), 0)
    if total < 60:
        return f"{total} с"
    minutes = total // 60
    if minutes < 60:
        return f"{minutes} мин"
    return f"{minutes // 60} ч {minutes % 60} мин"


async def check_once(repo: GptunnelIncidentsRepository) -> bool:
    """Один заход: спросить баланс и записать исход. True — провайдер отвечает.

    Отказ провайдера не бросает. Сбой нашей базы летит наружу, в цикл: без
    журнала проверка всё равно состоялась, и состояние в памяти уже обновлено.
    """
    now = datetime.now(UTC)
    try:
        await gptunnel.get_balance()
    except gptunnel.GptunnelError as e:
        if getattr(e, "not_configured", False):
            logger.info("GPTunnel ключ не задан в integrations — проверка пропущена")
            return True
        error = str(e)
        reason = short_error(error) or "Ошибка генерации"
        _last_check.update(checked_at=now, ok=False, error=error, reason=reason)
        incident = await repo.record_failure(reason=reason, error=error)
        failures = incident["failed_checks"]
        logger.warning(f"GPTunnel не отвечает | проверок подряд={failures} | {error}")
        if failures >= settings.GPTUNNEL_HEALTH_ALERT_AFTER_FAILURES and not incident["alerted"]:
            await repo.mark_alerted(incident["id"])
            ntfy.notify(
                "GPTunnel недоступен: генерации не работают",
                f"{reason}.\n"
                f"Проверок подряд без ответа: {failures}.\n"
                f"{error[:400]}\n"
                "Пока так, заявки в приложении ждут до пяти минут и падают с возвратом резерва.",
                tags="rotating_light",
                priority="high",
            )
        return False

    _last_check.update(checked_at=now, ok=True, error=None, reason=None)
    closed = await repo.close_open()
    if closed is not None:
        lasted = _duration((closed["ended_at"] - closed["started_at"]).total_seconds())
        logger.info(f"GPTunnel снова отвечает | сбой длился {lasted}")
        if closed["alerted"]:
            ntfy.notify(
                "GPTunnel снова отвечает",
                f"Сбой длился {lasted}: {closed['reason']}.",
                tags="white_check_mark",
            )
    return True


async def snapshot(repo: GptunnelIncidentsRepository) -> dict:
    """Состояние для админки: последняя проверка и недавние сбои."""
    incidents = await repo.list_recent(RECENT_INCIDENTS)
    if not _last_check:
        status = "unknown"
    else:
        status = "ok" if _last_check["ok"] else "down"
    return {
        "status": status,
        "checked_at": _last_check.get("checked_at"),
        "reason": _last_check.get("reason"),
        "error": _last_check.get("error"),
        "interval_seconds": settings.GPTUNNEL_HEALTH_INTERVAL_SECONDS,
        "incidents": incidents,
    }
