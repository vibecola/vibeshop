"""S3 (Yandex Object Storage) клиент. Заменяет прежний MediaBucket gRPC-клиент.

Сохраняет его интерфейс: upload_image, init_client, close_client — и ту же
форму возврата {"public_url", "variants"}.

Обработка изображений (EXIF-автоповорот, ресайз, webp-превью) раньше делалась
на стороне MediaBucket; теперь она здесь, через utils/image_processing.py —
побайтовую копию того же модуля, поэтому результат не меняется. PIL executed
в thread pool, чтобы не блокировать event loop воркера.

Ошибки хранилища поднимаются как RetriableError: воркер импорта полагается на
неё для повторной обработки задачи.
"""

import asyncio
import contextlib
import hashlib
import os

import aioboto3
import sentry_sdk
from botocore.exceptions import ClientError
from PIL import Image

from catalog_importer.utils.image_processing import (
    ImageProcessor,
    ProcessingParams,
    peek_extension,
)
from catalog_importer.utils.logging import get_logger
from catalog_importer.workers.errors import BusinessError, RetriableError

logger = get_logger("clients.s3")


def _traced(op: str, name: str):
    """Отрезок трассы, только если трасса есть (NEC-589).

    Вне транзакции (фоновая задача, выборка сказала «нет») SDK положил бы
    отрезок в общую глобальную область, и две параллельные загрузки, выходя из
    `with` не в том порядке, в каком вошли, оставили бы там чужой отрезок —
    к нему потом прилипали бы заголовки трассы в сообщениях очередей.
    """
    if sentry_sdk.get_current_span() is None:
        return contextlib.nullcontext()
    return sentry_sdk.start_span(op=op, name=name)

# Дефолты обработки (были в MediaBucket)
_MAX_W = 2000
_MAX_H = 2000
_THUMB_SIZE = 512

# Потолок одновременных обработок PIL на процесс — см. тот же комментарий в
# api-server/app/clients/s3.py. Воркер тянет картинки поставщиков пачками, и без
# семафора дефолтный пул asyncio.to_thread держит до 32 битмапов разом.
_IMAGE_CONCURRENCY = 4
_IMAGE_SEM = asyncio.Semaphore(_IMAGE_CONCURRENCY)

# Размер превью входит в ключ — см. тот же комментарий в api-server/app/clients/s3.py:
# ключи контент-адресные, поэтому без размера в имени превью разных размеров
# дрались бы за один объект. Значения обязаны совпадать с api-server, иначе один
# и тот же файл получит два разных ключа превью; это стережёт тест
# tests/test_s3_parity.py.


def _thumb_suffix(size: int) -> str:
    return f"_thumb{size}.webp"


_client = None
_client_cm = None
_bucket = ""
_public_base = ""


async def init_client(settings) -> None:
    """Поднять долгоживущий S3-клиент на всё время жизни воркера."""
    global _client, _client_cm, _bucket, _public_base
    if _client is not None:
        return
    _bucket = settings.s3_bucket
    _public_base = settings.s3_public_base
    session = aioboto3.Session()
    _client_cm = session.client(
        "s3",
        endpoint_url=settings.s3_endpoint or None,
        region_name=settings.s3_region,
        aws_access_key_id=settings.resolved_s3_access_key,
        aws_secret_access_key=settings.resolved_s3_secret_key,
    )
    _client = await _client_cm.__aenter__()


async def close_client() -> None:
    global _client, _client_cm
    if _client_cm is not None:
        try:
            await _client_cm.__aexit__(None, None, None)
        except Exception as exc:
            logger.warning("close_client failed | err=%s", exc)
    _client = None
    _client_cm = None


def _get_client():
    if _client is None:
        raise RetriableError("s3 client not initialized")
    return _client


def _content_type_for(ext: str, fallback: str = "application/octet-stream") -> str:
    return {
        ".jpg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(ext, fallback)


async def _put(key: str, data: bytes, content_type: str) -> None:
    client = _get_client()
    await client.put_object(
        Bucket=_bucket, Key=key, Body=data, ContentType=content_type
    )


async def _object_exists(key: str) -> bool:
    client = _get_client()
    try:
        await client.head_object(Bucket=_bucket, Key=key)
        return True
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


# Превью, которые могли лечь рядом с оригиналом: нынешнее и старое 200px без
# размера в имени.
_OWN_THUMB_SUFFIXES = (_thumb_suffix(_THUMB_SIZE), "_thumb.webp")


async def existing_own_image(url: str) -> tuple[str, str | None] | None:
    """Ссылка уже ведёт в наш бакет — отдать её как есть, с превью, если оно есть.

    Так приходят фото из выгрузки каталога. Скачать и залить их заново значило
    бы получить тот же снимок под другим ключом (ключ — хеш исходных байт, а в
    бакете лежат уже обработанные), и api-server заменил бы набор фото товара
    с пересчётом эмбеддингов — на каждом товаре каждой загрузки файла.

    None — ссылка чужая или объекта нет: тогда фото качается обычным путём.
    """
    if not _public_base or not url.startswith(f"{_public_base}/"):
        return None
    key = url[len(_public_base) + 1:]
    if not key or not await _object_exists(key):
        return None
    stem = os.path.splitext(key)[0]
    for suffix in _OWN_THUMB_SUFFIXES:
        if await _object_exists(f"{stem}{suffix}"):
            return url, f"{_public_base}/{stem}{suffix}"
    return url, None


async def _cached_upload(
    file_id: str, bucket: str, generate_thumbnail: bool,
    thumbnail_size: int, file_bytes: bytes,
) -> dict | None:
    """Готовый результат, если всё нужное уже в бакете; иначе None (обрабатываем).

    Требуем наличия и оригинала, и превью: если превью нет (старый объект залит
    без него либо с другим размером), идём обычным путём и дозаливаем недостающее.
    """
    ext = peek_extension(file_bytes)
    if ext is None:
        return None
    key = f"{bucket}/{file_id}{ext}"
    if not await _object_exists(key):
        return None
    variants: dict[str, str] = {}
    if generate_thumbnail:
        thumb_key = f"{bucket}/{file_id}{_thumb_suffix(thumbnail_size)}"
        if not await _object_exists(thumb_key):
            return None
        variants["thumbnail"] = f"{_public_base}/{thumb_key}"
    return {"public_url": f"{_public_base}/{key}", "variants": variants}


async def upload_image(
    file_bytes: bytes,
    filename: str,
    bucket: str,
    content_type: str,
    *,
    generate_thumbnail: bool = False,
    ttl_seconds: int = 0,
) -> dict:
    """Обработать и залить изображение в S3.

    `bucket` — логическая папка внутри S3-бакета (напр. products/imports);
    имя файла — sha256 исходных байтов (`file_bytes`), поэтому одинаковый файл
    всегда ложится на один ключ (без дублей, идемпотентная перезаливка).
    Хешируются именно исходные байты, а не результат обработки PIL, — иначе
    апгрейд Pillow менял бы каждый ключ.
    """
    file_id = hashlib.sha256(file_bytes).hexdigest()
    try:
        if not content_type.startswith("image/"):
            ext = os.path.splitext(filename)[1].lower()
            key = f"{bucket}/{file_id}{ext}"
            if not await _object_exists(key):
                await _put(key, file_bytes, content_type)
            public_url = f"{_public_base}/{key}"
            logger.debug("upload_image | bucket=%s public_url=%s", bucket, public_url)
            return {"public_url": public_url, "variants": {}}

        # Быстрый путь: ключ выводится из заголовка (Image.open не декодирует
        # пиксели), и если всё нужное уже в бакете — PIL не запускаем вовсе.
        # Ключи контент-адресные, так что совпадение хеша означает те же байты.
        cached = await _cached_upload(
            file_id, bucket, generate_thumbnail, _THUMB_SIZE, file_bytes)
        if cached is not None:
            logger.debug("upload_image | bucket=%s cached public_url=%s",
                         bucket, cached["public_url"])
            return cached

        params = ProcessingParams(_MAX_W, _MAX_H, generate_thumbnail, _THUMB_SIZE)
        async with _IMAGE_SEM:
            # Время в потоке трасса иначе видит дырой между отрезками S3 —
            # то же, что в api-server (app/clients/s3.py, NEC-589).
            with _traced("image.process", f"process {bucket}"):
                if generate_thumbnail:
                    main, ext, thumb = await asyncio.to_thread(
                        ImageProcessor.process_with_thumbnail, file_bytes, params
                    )
                else:
                    main, ext = await asyncio.to_thread(
                        ImageProcessor.process, file_bytes, params
                    )
                    thumb = None

        key = f"{bucket}/{file_id}{ext}"
        if not await _object_exists(key):
            await _put(key, main, _content_type_for(ext, fallback=content_type))
        public_url = f"{_public_base}/{key}"
        variants: dict[str, str] = {}
        if thumb is not None:
            thumb_key = f"{bucket}/{file_id}{_thumb_suffix(_THUMB_SIZE)}"
            if not await _object_exists(thumb_key):
                await _put(thumb_key, thumb, "image/webp")
            variants["thumbnail"] = f"{_public_base}/{thumb_key}"
    except RetriableError:
        raise
    except Image.DecompressionBombError as exc:
        # Картинка поставщика не станет меньше от повтора: RetriableError гоняла
        # бы её по кругу, поэтому — постоянная ошибка задачи.
        logger.warning("upload_image bomb | bucket=%s filename=%s err=%s",
                       bucket, filename, exc)
        raise BusinessError(f"image too large: {exc}") from exc
    except Exception as exc:
        raise RetriableError(f"s3 upload failed: {exc}") from exc

    logger.debug("upload_image | bucket=%s public_url=%s", bucket, public_url)
    return {"public_url": public_url, "variants": variants}
