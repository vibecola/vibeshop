from __future__ import annotations

from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import ResponseError


@dataclass(frozen=True, slots=True)
class Message:
    id: str
    fields: dict[str, str]


async def ensure_consumer_group(redis: Redis, *, stream: str, group: str) -> None:
    try:
        await redis.xgroup_create(stream, group, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def claim_or_read(
    redis: Redis,
    *,
    stream: str,
    group: str,
    consumer: str,
    min_idle_ms: int,
    block_ms: int,
    claim_first: bool = True,
) -> Message | None:
    """Взять сообщение: из pending-списка группы или новое из стрима.

    `claim_first=False` меняет порядок — сперва новое. Разбирать pending
    первым делом всегда нельзя: сообщение, которое почему-то не
    подтверждается, возвращается сюда снова и снова, и до XREADGROUP очередь
    не доходит вовсе. Так шестнадцать застрявших сообщений однажды остановили
    сто тысяч задач на фото на двое суток. Поэтому воркер чередует, а не
    выбирает раз и навсегда.
    """
    if claim_first:
        message = await _claim(
            redis, stream=stream, group=group, consumer=consumer, min_idle_ms=min_idle_ms
        )
        if message is not None:
            return message
        return await _read(
            redis, stream=stream, group=group, consumer=consumer, block_ms=block_ms
        )

    # Без ожидания: новых может не быть, а pending разобрать всё равно надо.
    message = await _read(
        redis, stream=stream, group=group, consumer=consumer, block_ms=None
    )
    if message is not None:
        return message
    message = await _claim(
        redis, stream=stream, group=group, consumer=consumer, min_idle_ms=min_idle_ms
    )
    if message is not None:
        return message
    return await _read(
        redis, stream=stream, group=group, consumer=consumer, block_ms=block_ms
    )


async def _claim(
    redis: Redis,
    *,
    stream: str,
    group: str,
    consumer: str,
    min_idle_ms: int,
) -> Message | None:
    autoclaim = await redis.xautoclaim(
        stream, group, consumer, min_idle_time=min_idle_ms, start_id="0-0", count=1,
    )
    if isinstance(autoclaim, (list, tuple)) and len(autoclaim) >= 2:
        entries = autoclaim[1]
        if entries:
            entry_id, fields = entries[0]
            return Message(id=str(entry_id), fields=_decode_fields(fields))
    return None


async def _read(
    redis: Redis,
    *,
    stream: str,
    group: str,
    consumer: str,
    block_ms: int | None,
) -> Message | None:
    response = await redis.xreadgroup(
        group, consumer, {stream: ">"}, count=1, block=block_ms
    )
    if not response:
        return None
    _, entries = response[0]
    if not entries:
        return None
    entry_id, fields = entries[0]
    return Message(id=str(entry_id), fields=_decode_fields(fields))


async def xack(redis: Redis, *, stream: str, group: str, message_id: str) -> None:
    await redis.xack(stream, group, message_id)


def _decode_fields(fields) -> dict[str, str]:
    if not fields:
        return {}
    out: dict[str, str] = {}
    for key, value in fields.items():
        k = key.decode() if isinstance(key, bytes) else str(key)
        v = value.decode() if isinstance(value, bytes) else str(value)
        out[k] = v
    return out
