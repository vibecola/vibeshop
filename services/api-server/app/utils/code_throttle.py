"""Антиспам и антиперебор для одноразовых кодов подтверждения по email.

Два примитива, общих для всех flow с кодом из письма (вход в мобильном
приложении, регистрация на сайте, смена почты, восстановление пароля):

* `claim_send_slot` — интервал между отправками кода на один адрес. Без него
  ручка отправки превращается в бесплатный рассыльщик писем по чужому ящику:
  IP-лимита недостаточно, он живёт в памяти процесса и снимается сменой IP.
* `bump_attempts` — счётчик попыток ввода кода.

Оба меняются в Redis **атомарно** (`SET NX` / `INCR`) и держатся в отдельных
ключах. Прежняя схема — прочитать JSON, увеличить поле, записать обратно —
обходится параллельными запросами: N одновременных попыток читают одно и то же
значение и пишут одно и то же, то есть счётчик растёт на 1 вместо N, и
6-значный код перебирается пачками мимо лимита.
"""

from fastapi import HTTPException, status

from app.redis import SafeRedis


async def claim_send_slot(redis: SafeRedis, key: str, cooldown_seconds: int) -> int:
    """Пытается занять слот отправки кода.

    Возвращает 0, если отправлять можно (слот занят за нами), иначе — сколько
    секунд осталось до следующей разрешённой отправки.
    """
    if await redis.set_nx(key, "1", ex=cooldown_seconds):
        return 0

    remaining = await redis.ttl(key)
    # Ключ мог истечь между SET NX и TTL — формально слот уже свободен, но
    # повторять попытку не будем: одной секунды ожидания достаточно.
    return remaining if remaining > 0 else 1


async def enforce_send_cooldown(
    redis: SafeRedis,
    key: str,
    cooldown_seconds: int,
    *,
    detail: str = "Код уже отправлен. Повторный запрос будет доступен позже",
) -> None:
    """`claim_send_slot`, но при занятом слоте бросает 429 с `Retry-After`.

    Не годится для ручек, которые обязаны отвечать одинаково независимо от
    существования адреса (восстановление пароля) — там 429 стал бы оракулом
    перебора почт; используйте `claim_send_slot` и молчаливый выход.
    """
    remaining = await claim_send_slot(redis, key, cooldown_seconds)
    if remaining:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(remaining)},
        )


async def bump_attempts(redis: SafeRedis, key: str, *, ttl_seconds: int) -> int:
    """Атомарно увеличивает счётчик попыток ввода кода и возвращает номер
    текущей попытки (первая — 1).

    Вызывать нужно ДО сверки кода: иначе параллельные запросы успеют сравнить
    свои варианты раньше, чем счётчик дойдёт до лимита.

    Redis недоступен (`INCR` вернул None) — 503: без работающего счётчика
    проверять код нельзя, это и есть защита от перебора.
    """
    attempts = await redis.incr(key)
    if attempts is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Сервис временно недоступен, попробуйте позже",
        )
    # Счётчик не должен пережить сам запрос кода; TTL обновляется на каждой
    # попытке — ключ гарантированно уйдёт, даже если процесс упал после INCR.
    await redis.expire(key, ttl_seconds)
    return attempts
