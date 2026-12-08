
import redis.asyncio as aioredis
from fastapi import Request
from redis.exceptions import RedisError

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("redis")


class SafeRedis:
    """Обёртка над aioredis.Redis с graceful degrade при ошибках Redis."""

    def __init__(self, client: aioredis.Redis) -> None:
        self._client = client

    async def get(self, key: str) -> str | None:
        try:
            return await self._client.get(key)
        except RedisError as e:
            logger.warning(f"Redis GET failed (key={key}): {e}")
            return None

    async def getdel(self, key: str) -> str | None:
        """Атомарно читает и удаляет ключ (Redis GETDEL, 6.2+).

        Используется для single-consume одобренного запроса магической ссылки:
        только один параллельный опрос получит значение и создаст сессию.
        """
        try:
            return await self._client.getdel(key)
        except RedisError as e:
            logger.warning(f"Redis GETDEL failed (key={key}): {e}")
            return None

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        try:
            await self._client.set(key, value, ex=ex)
        except RedisError as e:
            logger.warning(f"Redis SET failed (key={key}): {e}")

    async def set_nx(self, key: str, value: str, ex: int) -> bool:
        """SET key value EX ex NX — ставит ключ, только если его ещё нет.

        Возвращает True, если ключ поставлен нами (слот занят), False — если он
        уже существовал. Атомарность важна: пара `ttl()` + `set()` обходится
        гонкой — параллельные запросы все видят пустой TTL и все проходят.

        При недоступности Redis отвечаем True (fail-open): вернуть False значило
        бы заблокировать легитимных пользователей, а на этом примитиве держится
        только антиспам, не аутентификация.
        """
        try:
            return bool(await self._client.set(key, value, ex=ex, nx=True))
        except RedisError as e:
            logger.warning(f"Redis SET NX failed (key={key}): {e}")
            return True

    async def set_nx_many(self, keys: list[str], ex: int) -> list[bool]:
        """SET NX пачкой: тот же смысл, что set_nx, но за один round-trip.

        Нужен там, где решение принимается сразу по десяткам ключей — приём
        батча видео-просмотров ставит по ключу на каждую сессию, и полсотни
        round-trip'ов в Redis на один HTTP-запрос свели бы приём аналитики к
        задержке сети.

        При недоступности Redis — все True (fail-open), как в set_nx.
        """
        if not keys:
            return []
        try:
            async with self._client.pipeline() as pipe:
                for key in keys:
                    pipe.set(key, "1", ex=ex, nx=True)
                return [bool(r) for r in await pipe.execute()]
        except RedisError as e:
            logger.warning(f"Redis pipelined SET NX failed ({len(keys)} keys): {e}")
            return [True] * len(keys)

    async def incrby_with_ttl(self, key: str, amount: int, ex: int) -> int | None:
        """INCRBY + EXPIRE одним пайплайном; возвращает новое значение.

        EXPIRE ставится безусловно, а не только при создании ключа: лишний
        сдвиг TTL здесь безвреден (окна и так скользящие), а ветка «ключ уже
        есть» стоила бы отдельного round-trip. Redis недоступен → None, и
        вызывающий сам решает, как жить без счётчика.
        """
        try:
            async with self._client.pipeline() as pipe:
                pipe.incrby(key, amount)
                pipe.expire(key, ex)
                results = await pipe.execute()
            return int(results[0])
        except (RedisError, ValueError, IndexError) as e:
            logger.warning(f"Redis INCRBY failed (key={key}): {e}")
            return None

    async def incrby_many(
        self, items: list[tuple[str, int]], ex: int
    ) -> list[int | None]:
        """INCRBY + EXPIRE пачкой: тот же смысл, что incrby_with_ttl, но за один
        round-trip.

        Нужен там же, где set_nx_many: приём батча видео-просмотров считает
        счётчик на каждое видео в пачке, и полсотни round-trip'ов в Redis на
        один HTTP-запрос свели бы приём аналитики к задержке сети.

        При недоступности Redis — все None, как в incrby_with_ttl.
        """
        if not items:
            return []
        try:
            async with self._client.pipeline() as pipe:
                for key, amount in items:
                    pipe.incrby(key, amount)
                    pipe.expire(key, ex)
                results = await pipe.execute()
            # На каждый ключ в пайплайне два ответа: INCRBY и EXPIRE.
            return [int(results[i * 2]) for i in range(len(items))]
        except (RedisError, ValueError, IndexError) as e:
            logger.warning(f"Redis pipelined INCRBY failed ({len(items)} keys): {e}")
            return [None] * len(items)

    async def delete(self, *keys: str) -> None:
        try:
            await self._client.delete(*keys)
        except RedisError as e:
            logger.warning(f"Redis DELETE failed (keys={keys}): {e}")

    async def zadd_pruned(
        self, key: str, member: str, score: float, prune_below: float, ex: int
    ) -> None:
        """ZADD + отсечение членов со score ниже prune_below + EXPIRE одним пайплайном.

        Для индексов с истекающими членами: score — момент истечения, и запись
        нового заодно выкидывает всё, что уже истекло. У SET такой уборки нет —
        значения-ключи исчезают по своему TTL, а имена копятся в множестве, пока
        кто-нибудь не вызовет SREM именно на них.
        """
        try:
            async with self._client.pipeline() as pipe:
                pipe.zadd(key, {member: score})
                pipe.zremrangebyscore(key, "-inf", prune_below)
                pipe.expire(key, ex)
                await pipe.execute()
        except RedisError as e:
            logger.warning(f"Redis ZADD failed (key={key}): {e}")

    async def zmembers(self, key: str) -> list[str]:
        try:
            return await self._client.zrange(key, 0, -1)
        except RedisError as e:
            logger.warning(f"Redis ZRANGE failed (key={key}): {e}")
            return []

    async def zrem(self, key: str, *members: str) -> None:
        try:
            await self._client.zrem(key, *members)
        except RedisError as e:
            logger.warning(f"Redis ZREM failed (key={key}): {e}")

    async def srem(self, key: str, *members: str) -> None:
        try:
            await self._client.srem(key, *members)
        except RedisError as e:
            logger.warning(f"Redis SREM failed (key={key}): {e}")

    async def mget(self, *keys: str) -> list:
        try:
            return await self._client.mget(*keys)
        except RedisError as e:
            logger.warning(f"Redis MGET failed: {e}")
            return [None] * len(keys)

    async def smembers(self, key: str) -> set:
        try:
            return await self._client.smembers(key)
        except RedisError as e:
            logger.warning(f"Redis SMEMBERS failed (key={key}): {e}")
            return set()

    async def incr(self, key: str) -> int | None:
        try:
            return await self._client.incr(key)
        except RedisError as e:
            logger.warning(f"Redis INCR failed (key={key}): {e}")
            return None

    async def expire(self, key: str, seconds: int) -> None:
        try:
            await self._client.expire(key, seconds)
        except RedisError as e:
            logger.warning(f"Redis EXPIRE failed (key={key}): {e}")

    async def ttl(self, key: str) -> int:
        try:
            return await self._client.ttl(key)
        except RedisError as e:
            logger.warning(f"Redis TTL failed (key={key}): {e}")
            return -2

    async def pipeline(self, commands: list) -> None:
        """Выполняет список команд через pipeline.

        commands — список кортежей: [("set", key, value, {"ex": ttl}), ("sadd", key, member), ...]
        """
        try:
            async with self._client.pipeline() as pipe:
                for cmd in commands:
                    method_name = cmd[0]
                    args = cmd[1:-1] if isinstance(cmd[-1], dict) else cmd[1:]
                    kwargs = cmd[-1] if isinstance(cmd[-1], dict) else {}
                    getattr(pipe, method_name)(*args, **kwargs)
                await pipe.execute()
        except RedisError as e:
            logger.warning(f"Redis pipeline failed: {e}")

    async def xadd(
        self,
        name: str,
        fields: dict[str, str],
        maxlen: int | None = None,
        approximate: bool = True,
    ) -> str | None:
        try:
            return await self._client.xadd(
                name, fields, maxlen=maxlen, approximate=approximate
            )
        except RedisError as e:
            logger.warning(f"Redis XADD failed (stream={name}): {e}")
            return None

    async def xadd_many(
        self,
        name: str,
        records: list[dict[str, str]],
        maxlen: int | None = None,
        approximate: bool = True,
    ) -> int:
        """XADD пачкой в один стрим за один round-trip; возвращает число записей.

        Нужен там же, где set_nx_many и incrby_many: батч показов карточек — до
        двух сотен объектов в одном HTTP-запросе, и XADD на каждый превратил бы
        приём аналитики в двести последовательных походов в Redis.

        Пайплайн — не транзакция: частичной атомарности здесь и не требуется,
        события независимы, а недоехавшее приложение дошлёт (дедупликация по
        event_id на стороне воркера). Redis недоступен — 0, как и одиночный
        xadd, который в этом случае возвращает None: аналитика не должна ронять
        запрос.
        """
        if not records:
            return 0
        try:
            async with self._client.pipeline() as pipe:
                for fields in records:
                    pipe.xadd(name, fields, maxlen=maxlen, approximate=approximate)
                results = await pipe.execute()
            return len(results)
        except RedisError as e:
            logger.warning(
                f"Redis pipelined XADD failed (stream={name}, "
                f"records={len(records)}): {e}"
            )
            return 0

    async def publish(self, channel: str, payload: str) -> int:
        """Публикует сообщение в pub/sub канал; при недоступности Redis — 0.

        Ошибка глотается по той же причине, что и в xadd: канал доставляет
        уведомления, а истина лежит в БД. Не доехавшее событие означает, что
        собеседник увидит сообщение при следующем запросе или переподключении,
        и это несравнимо лучше, чем уронить сам POST с сообщением.

        Возвращает число подписчиков, получивших сообщение — это не гарантия
        доставки, а диагностика: ноль на живом Redis означает, что событие
        некому было отдать.
        """
        try:
            return int(await self._client.publish(channel, payload))
        except RedisError as e:
            logger.warning(f"Redis PUBLISH failed (channel={channel}): {e}")
            return 0

    def pubsub(self):
        """Сырой pub/sub-объект для подписчика.

        Без обёртки намеренно: подписчик — долгоживущий цикл, которому нужно
        видеть разрывы связи и переподписываться, а graceful degrade здесь
        означал бы тихо замолчавший канал.
        """
        return self._client.pubsub()

    async def aclose(self) -> None:
        await self._client.aclose()


async def create_redis_pool() -> SafeRedis:
    """Создаёт async Redis-клиент, обёрнутый в SafeRedis."""
    client = aioredis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
    )
    return SafeRedis(client)


async def get_redis(request: Request) -> SafeRedis:
    """FastAPI-зависимость для получения Redis из app.state."""
    return request.app.state.redis
