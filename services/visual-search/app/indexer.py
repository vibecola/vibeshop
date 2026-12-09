"""Redis Stream consumer: job {image_id} -> получить фото -> embed -> UPDATE колонки.

Событийная индексация каталога. Идемпотентно: повторный job на уже посчитанное фото
перезапишет тем же вектором. concurrency=1 (один consumer, count=1) + общий пул
инференса = «хороший сосед» онлайн-запросам на 4 ядрах.

image_url бывает двух видов: абсолютный URL ("http(s)://..") — качаем по HTTP; иначе
относительный путь ("/static/mediabucket/..") — читаем напрямую с общего volume
frontend-static (:ro), полный путь = MEDIA_ROOT + хвост.
"""
from pathlib import Path

import httpx
import redis.asyncio as aioredis
from redis.exceptions import ResponseError, TimeoutError as RedisTimeoutError

from app.config import (
    REDIS_URL,
    EMBED_STREAM,
    EMBED_GROUP,
    EMBED_CONSUMER,
    EMBEDDING_MODEL,
    MEDIA_ROOT,
    MEDIA_URL_PREFIX,
)
from app.embedder import Embedder
from app.db import pool, to_pgvector
from app.logging import get_logger

logger = get_logger("indexer")

UPDATE_SQL = """
    UPDATE mydb.product_images
       SET image_embedding = $1::vector, embedding_model = $2
     WHERE id = $3
"""
SELECT_URL_SQL = "SELECT image_url FROM mydb.product_images WHERE id = $1"


def _resolve_path(image_url: str) -> Path:
    """image_url ("/static/mediabucket/..") -> путь на общем volume под MEDIA_ROOT."""
    rel = image_url.removeprefix(MEDIA_URL_PREFIX).lstrip("/")
    return Path(MEDIA_ROOT) / rel


async def _fetch_bytes(
    http: httpx.AsyncClient, image_id: int, image_url: str
) -> bytes | None:
    """Байты фото: абсолютный URL -> HTTP, относительный путь -> диск. None = пропуск."""
    if image_url.startswith(("http://", "https://")):
        resp = await http.get(image_url, timeout=30, follow_redirects=True)
        resp.raise_for_status()
        return resp.content
    path = _resolve_path(image_url)
    if not path.is_file():
        logger.warning(f"image {image_id}: файл не найден {path} — пропуск")
        return None  # файла нет на диске — не ретраить бесконечно, ACK
    return path.read_bytes()


async def _process(
    embedder: Embedder, http: httpx.AsyncClient, image_id: int
) -> None:
    async with pool().acquire() as conn:
        row = await conn.fetchrow(SELECT_URL_SQL, image_id)
        if row is None or not row["image_url"]:
            return  # фото удалили — job устарел, просто ACK
        data = await _fetch_bytes(http, image_id, row["image_url"])
        if data is None:
            return
        vec = await embedder.embed_async(data)  # общий пул инференса
        await conn.execute(UPDATE_SQL, to_pgvector(vec), EMBEDDING_MODEL, image_id)


async def run(embedder: Embedder) -> None:
    r = aioredis.from_url(REDIS_URL, decode_responses=True)
    try:
        await r.xgroup_create(EMBED_STREAM, EMBED_GROUP, id="0", mkstream=True)
    except ResponseError as e:
        if "BUSYGROUP" not in str(e):  # BUSYGROUP — группа уже есть, это норма
            raise
    logger.info(f"indexer слушает stream={EMBED_STREAM} group={EMBED_GROUP}")
    async with httpx.AsyncClient() as http:
        while True:
            try:
                resp = await r.xreadgroup(
                    EMBED_GROUP, EMBED_CONSUMER, {EMBED_STREAM: ">"}, count=1, block=5000
                )
            except RedisTimeoutError:
                # Блокирующее чтение истекло на простаивающем стриме — норма, перечитаем.
                continue
            if not resp:
                continue
            for _stream, entries in resp:
                for msg_id, fields in entries:
                    try:
                        await _process(embedder, http, int(fields["image_id"]))
                        await r.xack(EMBED_STREAM, EMBED_GROUP, msg_id)
                    except Exception as e:
                        # не ACK — job остаётся в PEL, повторим (XAUTOCLAIM/reaper — рычаг на потом)
                        logger.warning(f"embed job {msg_id} failed: {e}")
